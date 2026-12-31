"""Owner acting as the only local worker. All client observations are synthetic."""
import argparse
import csv
import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'src/low-altitude-policy/scripts/batch.py'
SPEC = importlib.util.spec_from_file_location('batch_automation', SCRIPT)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class OwnerAutomationTests(unittest.TestCase):
    table = 'table-sample'
    tab = 'grid-sample'
    actor = '示例负责人'
    task = 'DEMO'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        home = self.root / 'profile'
        home.mkdir()
        self.work = self.root / 'sample work'
        self.work.mkdir()
        self.now = datetime(2030, 4, 3, 9, tzinfo=timezone(timedelta(hours=8)))
        for mock in (patch.dict(os.environ, {'HOME': str(home), 'USERPROFILE': str(home)}),
                     patch.object(batch, '_board_time', side_effect=lambda: self.now)):
            mock.start()
            self.addCleanup(mock.stop)
        self.assertEqual(Path.home(), home)
        self.sheet = self.root / 'sheet.csv'
        self.facts = self.root / 'facts.json'
        self.window = self.root / 'window.json'
        target = '资料库/团队资料/示例组/演示政策'
        self.observation = dict(工作空间=str(self.work), 用户UID='sample-owner', 类型='在线CSV',
                                表标识=self.table, 子表标识=self.tab, 空间标识='space-sample',
                                根目录标识='folder-sample', 目标=target, 完整=True, 可读=True,
                                可追加=True, 可归档=True)
        draft = batch._board_event(类型='草稿', 任务号=self.task, 状态='待发布', 优先级='P0',
                                   地区='示例省/演示市', 任务内容='核对栏目, "示例"及附件')
        batch.board_write(self.sheet, [draft])
        init = self.root / 'init.csv'
        self.board('init', '--target', target, '--space-id', 'space-sample',
                   '--folder-id', 'folder-sample', '--name', self.actor, '--out', init)
        with self.sheet.open('ab') as f:
            f.write(init.read_bytes().partition(b'\n')[2])
        initial = batch.board_read(init)[0]['记录号']
        self.binding = self.auto('bind', '--table-id', self.table, '--tab-id', self.tab,
                                 '--space-id', 'space-sample', '--folder-id', 'folder-sample',
                                 '--initial-id', initial)
        self.assertEqual((self.binding['角色'], self.binding['成员名']), ('负责人', self.actor))
        self.assertFalse(self.binding['多人协作'])
        self.assertCountEqual(self.binding['职责'], ['管理', '采集'])

    def cli(self, *argv, reject=False):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', [str(SCRIPT), *map(str, argv)]), redirect_stdout(out), redirect_stderr(err):
            if reject:
                with self.assertRaises(SystemExit, msg=out.getvalue()) as failure:
                    batch.main()
                self.assertEqual(failure.exception.code, 2)
                self.assertNotIn('unrecognized arguments', err.getvalue())
                self.assertNotIn('invalid choice', err.getvalue())
                self.assertFalse(out.getvalue())
                return
            try:
                result = batch.main()
            except SystemExit:
                self.fail(err.getvalue())
            self.assertEqual(result, 0, err.getvalue())
            return json.loads(out.getvalue())

    def board(self, action, *options):
        return self.cli('board', action, '--table-id', self.table, '--sheet', self.sheet, *options)

    def auto_args(self, action, *options):
        facts = dict(self.observation, 读取时间=self.now.isoformat(),
                     总表摘要=hashlib.sha256(self.sheet.read_bytes()).hexdigest())
        self.facts.write_text(json.dumps(facts), encoding='utf-8')
        return ['auto', action, '--workspace', self.work, '--sheet', self.sheet, '--facts', self.facts, *options]

    def auto(self, action, *options, reject=False):
        before = self.sheet.read_bytes()
        result = self.cli(*self.auto_args(action, *options), reject=reject)
        self.assertEqual(before, self.sheet.read_bytes(), 'Only the simulated client may edit the table')
        return result

    def tick(self):
        result = self.auto('tick')
        self.assertIs(result['禁止自动评判'], True)
        self.assertIs(result['核对收件'], False)
        self.assertIs(result['本机直接回写'], True)
        self.assertIn('在途记录号', result)
        self.assertIn('待评判数', result)
        return result

    def finish(self, view):
        self.auto('finish', '--run', view['运行号'])

    def window_args(self, written):
        used = len(batch.board_read(self.sheet)) + 1
        target = used if written else used + 1
        window = dict(表标识=self.table, 子表标识=self.tab, 容量行数=200, 容量列数=26,
                      已用区域=f'A1:R{used}', 目标区域=f'A{target}:R{target}',
                      目标全空=not written, 读取时间=self.now.isoformat())
        self.window.write_text(json.dumps(window), encoding='utf-8')
        return ['--window', self.window]

    def append(self, *source, prepared=None):
        before = batch.board_read(self.sheet)
        if prepared is None:
            prepared = self.auto('prepare', *source, *self.window_args(False))
        self.assertIs(prepared['允许写入'], True)
        target = len(before) + 2
        self.assertEqual(prepared['目标区域'], f'A{target}:R{target}')
        cells = list(csv.reader([prepared['数据行']], strict=True))
        self.assertEqual([len(line) for line in cells], [18])
        self.assertEqual(cells[0][1], prepared['记录号'])
        with self.sheet.open('ab') as f:
            f.write((prepared['数据行']+'\r\n').encode('utf-8'))
        confirmed = self.auto('confirm', *source, *self.window_args(True))
        self.assertIs(confirmed['允许写入'], False)
        self.assertEqual(confirmed['记录号'], prepared['记录号'])
        after = batch.board_read(self.sheet)
        self.assertEqual(before, after[:-1])
        return after[-1]

    def publish(self):
        delta = self.root / 'publish.csv'
        self.board('publish', '--task', self.task, '--to', self.actor, '--out', delta)
        self.auto('prepare', '--delta', delta, *self.window_args(False), reject=True)
        row = self.append('--delta', delta, '--human')
        self.assertEqual((row['状态'], row['执行端']), ('待领取', self.actor))

    def packet(self, view, action):
        self.assertIs(view['允许开工'], False)
        items = view['待投递或核对']
        self.assertEqual([p['动作'] for p in items], [action])
        item = items[0]
        path = Path(item['文件'])
        self.assertTrue(path.resolve().is_relative_to(self.root))
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), item['摘要值'])
        self.assertEqual(batch.read(path)['行']['操作端'], self.actor)
        return path

    def claim(self):
        self.publish()
        expected = self.tick()
        pending = self.packet(expected, '领取')
        self.finish(expected)
        again = self.tick()
        self.assertEqual(self.packet(again, '领取'), pending)
        before = self.board('show')
        self.assertEqual(len(before['可领取']), 1)
        self.assertFalse(before['本人执行中'])
        grant = self.auto('prepare', '--packet', pending, *self.window_args(False))
        busy = self.auto('resume', '--run', again['运行号'])
        self.assertEqual(busy['在途记录号'], grant['记录号'])
        self.assertFalse(busy['允许开工'])
        self.assertFalse(busy.get('待投递或核对'))
        claimed = self.append('--packet', pending, prepared=grant)
        working = self.auto('resume', '--run', again['运行号'])
        self.assertEqual(working['运行号'], again['运行号'])
        self.assertFalse(working['在途记录号'])
        self.assertIs(working['允许开工'], True)
        self.assertEqual(working['任务'], claimed)
        self.assertEqual(claimed['状态'], '执行中')
        return working

    def deliver(self, work, event):
        action, state = ('提交', '待验收') if event == 'submit' else ('受阻', '受阻')
        queued = self.auto('queue', '--run', work['运行号'], '--event', event,
                           '--task', self.task, '--head', work['任务']['记录号'],
                           '--result', '模拟结果, "分项核对"', '--evidence', '示例证据第七页')
        packet = self.packet(queued, action)
        sent = self.append('--packet', packet)
        self.assertEqual(sent['状态'], state)
        self.assertEqual(sent['上一记录'], work['任务']['记录号'])
        self.finish(work)
        for _ in range(2):
            audit = self.tick()
            self.assertEqual(audit['待评判数'], 1)
            self.assertFalse(audit['允许开工'])
            self.assertFalse(audit.get('待投递或核对'))
            self.finish(audit)
        self.assertEqual(self.board('show')['待本人评判'], [sent])
        return sent

    def test_owner_claim_submit_and_manual_review(self):
        self.assertEqual(self.board('show')['待发布'], [self.task])
        idle = self.tick()
        self.assertEqual(idle['待评判数'], 0)
        self.assertFalse(idle['允许开工'])
        self.assertFalse(idle.get('待投递或核对'))
        self.finish(idle)
        sent = self.deliver(self.claim(), 'submit')
        delta = self.root / 'review.csv'
        self.board('accept', '--task', self.task, '--head', sent['记录号'],
                   '--comment', '人工演示复核', '--human', '--out', delta)
        self.reject_forgery(batch.board_read(delta)[0])
        self.auto('prepare', '--delta', delta, *self.window_args(False), reject=True)
        self.assertEqual(self.board('show')['待本人评判'], [sent])
        self.append('--delta', delta, '--human')
        self.assertEqual(self.board('show')['任务状态'], {'已通过': 1})
        self.assertFalse([r for r in batch.board_read(self.sheet) if r['类型'] == '成员'])

    def test_local_index_at_most_once_before_submission(self):
        work = self.claim()
        body = b'synthetic test bytes'
        info = dict(标题='示例办法', 制发机关='演示市示例局', 发文地区='示例省/演示市',
                    原文链接='https://example.gov.cn/fictional.html', 本件文号='示例〔2030〕2号',
                    文件标识='fictional-file', 远端路径=self.binding['目标']+'/市级/示例办法.html',
                    大小=len(body), 摘要值=hashlib.sha256(body).hexdigest(), 已核=True)
        data = self.root / 'receipt.json'
        batch.write(data, info)
        args = ['--run', work['运行号'], '--task', self.task, '--head', work['任务']['记录号']]
        queue = self.auto('queue', *args, '--event', 'index', '--data', data)
        packet = self.packet(queue, '登记')
        blocked = self.auto('queue', *args, '--event', 'submit', '--result', '尚未登记', '--evidence', '模拟凭据')
        self.assertEqual(self.packet(blocked, '登记'), packet)
        self.assertEqual(self.board('show')['当前原件索引数'], 0)
        row = self.append('--packet', packet)
        self.assertEqual((row['类型'], row['结果']), ('原件', batch.policy_key(info)))
        self.assertFalse(self.auto('queue', *args, '--event', 'index', '--data', data).get('待投递或核对'))
        self.deliver(work, 'submit')
        self.assertEqual(self.board('show')['当前原件索引数'], 1)
        self.assertEqual(sum(r['类型'] == '原件' for r in batch.board_read(self.sheet)), 1)

    def test_owner_renew_and_report_block(self):
        old = self.claim()
        self.finish(old)
        self.now += timedelta(minutes=90)
        renewal = self.tick()
        renewed = self.append('--packet', self.packet(renewal, '续期'))
        self.finish(renewal)
        self.assertGreater(renewed['期限'], old['任务']['期限'])
        current = self.tick()
        self.assertTrue(current['允许开工'])
        self.assertEqual(current['任务'], renewed)
        self.auto('queue', '--run', current['运行号'], '--event', 'submit',
                  '--task', self.task, '--head', old['任务']['记录号'],
                  '--result', '旧轮次', '--evidence', '旧证据', reject=True)
        self.deliver(current, 'block')

    def reject_forgery(self, event):
        root, _ = batch._collab_home()
        path = root / batch._auto_name(event)
        batch.write(path, batch._auto_packet(self.binding, event))
        self.auto('prepare', '--packet', path, *self.window_args(False), reject=True)
        self.assertIsNone(batch.writer_pending(self.binding))

    def test_management_event_and_unqueued_owner_event_rejected(self):
        delta = self.root / 'proposed.csv'
        self.board('publish', '--task', self.task, '--to', self.actor, '--out', delta)
        self.reject_forgery(batch.board_read(delta)[0])
        self.publish()
        view = self.tick()
        packet = self.packet(view, '领取')
        event = batch.read(packet)['行']
        copied = self.root / packet.name
        copied.write_bytes(packet.read_bytes())
        self.auto('prepare', '--packet', copied, *self.window_args(False), reject=True)
        self.auto('prepare', '--packet', packet, '--origin', copied, *self.window_args(False), reject=True)
        spoof = self.root / 'claim.csv'
        batch.board_write(spoof, [event])
        self.auto('prepare', '--delta', spoof, '--human', *self.window_args(False), reject=True)
        shortened = (self.now + timedelta(minutes=90)).isoformat()
        altered = batch._board_event(**dict(event, 期限=shortened, 记录号=''))
        self.reject_forgery(altered)
        self.append('--packet', packet)
        self.finish(view)

    def test_competing_ticks_share_one_local_run(self):
        self.publish()
        parser = argparse.ArgumentParser()
        batch.auto_parser(parser.add_subparsers())
        args = parser.parse_args(list(map(str, self.auto_args('tick'))))
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(batch.auto_run, [args, args]))
        self.assertTrue(all(r['允许开工'] is False for r in replies))
        self.assertEqual(sum(bool(r.get('运行号')) for r in replies), 1)
        self.assertEqual(sum(bool(r.get('待投递或核对')) for r in replies), 1)
        first = next(r for r in replies if r.get('运行号'))
        claim = self.packet(first, '领取')
        self.auto('finish', '--run', 'not-this-run', reject=True)
        self.auto('heartbeat', '--run', first['运行号'])
        self.now += timedelta(minutes=30)
        recovered = self.tick()
        self.assertNotEqual(first['运行号'], recovered['运行号'])
        self.assertEqual(self.packet(recovered, '领取'), claim)
        self.auto('finish', '--run', first['运行号'], reject=True)
        self.auto('resume', '--run', first['运行号'], reject=True)
        self.finish(recovered)


if __name__ == '__main__':
    unittest.main()
