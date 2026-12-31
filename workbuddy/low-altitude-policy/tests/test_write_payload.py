"""No remote I/O. Exercise exactly the bytes supplied to a simulated A:R writer."""
import csv
import hashlib
import unittest
from pathlib import Path
from unittest.mock import patch

import test_automation as fixture

b = fixture.batch


class WritePayload(unittest.TestCase):
    def setUp(self):
        self.c = fixture.OwnerAutomationTests()
        self.addCleanup(self.c.doCleanups)
        self.c.setUp()
        c = self.c
        self.delta = c.root / 'publish.csv'
        result = c.board('publish', '--task', c.task, '--to', c.actor, '--out', self.delta)
        self.assertTrue(result['差量含表头'])
        self.assertFalse(result['允许直接写表'])
        self.args = ('--delta', self.delta, '--human')

    def check(self, source, expected):
        c = self.c
        grant = c.auto('prepare', *source, *c.window_args(False))
        path = Path(grant['写入文件'])
        self.assertEqual(path.parent, b._collab_home()[0])
        data = path.read_bytes()
        self.assertTrue(grant['允许写入'])
        self.assertFalse(grant['含表头'])
        self.assertEqual((grant['写入行数'], grant['写入列数']), (1, 18))
        self.assertEqual(grant['写入SHA256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(grant['数据行'].encode(), data)
        self.assertFalse(data.startswith(b'\xef\xbb\xbf'))
        self.assertFalse(b'\r' in data or b'\n' in data)
        self.assertEqual(list(csv.reader([data.decode()], strict=True)),
                         [[expected[k] for k in b.BOARD_FIELDS]])
        self.assertEqual(grant['记录号'], expected['记录号'])
        with self.assertRaises(ValueError):
            b.board_read(path)  # a transfer body must never be accepted as a full table/delta
        before = b.board_read(c.sheet)
        with c.sheet.open('ab') as stream:
            stream.write(data + b'\r\n')
        ack = c.auto('confirm', *source, *c.window_args(True))
        self.assertFalse(ack['允许写入'])
        self.assertNotIn('写入文件', ack)
        self.assertEqual(b.board_read(c.sheet), before + [expected])
        return grant

    def test_manager_and_local_packet_bytes(self):
        original = self.delta.read_bytes()
        self.check(self.args, b.board_read(self.delta)[0])
        self.assertEqual(self.delta.read_bytes(), original)
        c = self.c
        packet = c.packet(c.tick(), '领取')
        self.check(('--packet', packet), b.read(packet)['行'])
        duplicate = c.auto('prepare', '--packet', packet, *c.window_args(False))
        self.assertFalse(duplicate['允许写入'])
        self.assertNotIn('写入文件', duplicate)

    def test_document_index_appends_only_row_43(self):
        c = self.c
        drafts = c.root / 'synthetic.csv'
        b.board_write(drafts, [b._board_event(类型='草稿',任务号=f'PLAN{i}',状态='待发布',
                       优先级='P1',地区='示例省',任务内容=f'示例计划{i}') for i in range(37)])
        with c.sheet.open('ab') as stream:
            stream.write(drafts.read_bytes().partition(b'\n')[2])
        self.check(self.args, b.board_read(self.delta)[0])
        view = c.tick()
        packet = c.packet(view, '领取')
        self.check(('--packet', packet), b.read(packet)['行'])
        work = c.auto('resume', '--run', view['运行号'])
        receipt = c.root / 'receipt.json'
        b.write(receipt, dict(标题='示例办法', 制发机关='演示市示例局', 发文地区='示例省/演示市',
                原文链接='https://example.gov.cn/demo.pdf', 本件文号='示例〔2030〕2号',
                文件标识='fictional-file', 远端路径=c.binding['目标']+'/国家/示例省/演示市/示例办法/正文.pdf',
                大小=4, 摘要值=hashlib.sha256(b'demo').hexdigest(), 已核=True))
        queued = c.auto('queue', '--run', view['运行号'], '--task', c.task,
                        '--head', work['任务']['记录号'], '--event', 'index', '--data', receipt)
        packet = c.packet(queued, '登记')
        before = c.sheet.read_bytes()
        grant = self.check(('--packet', packet), b.read(packet)['行'])
        self.assertEqual(grant['目标区域'], 'A43:R43')
        self.assertEqual(c.sheet.read_bytes(), before + Path(grant['写入文件']).read_bytes() + b'\r\n')
        self.assertEqual(c.board('show')['当前原件索引数'], 1)

    def test_accidental_whole_delta_stops_without_altering_sheet_or_pending(self):
        c = self.c
        grant = c.auto('prepare', *self.args, *c.window_args(False))
        prior = c.sheet.read_bytes()
        for raw in (self.delta.read_bytes(), self.delta.read_bytes()[3:]):
            snapshot = prior + raw
            c.sheet.write_bytes(snapshot)
            with self.assertRaisesRegex(ValueError, r'第 4 行.*重复表头.*禁止自动删行'):
                b.board_read(c.sheet)
            c.auto('confirm', *self.args, '--window', c.window, reject=True)
            c.auto('prepare', *self.args, '--window', c.window, reject=True)
            self.assertEqual(c.sheet.read_bytes(), snapshot)
            self.assertEqual(b.writer_pending(c.binding), grant['记录号'])

    def test_local_storage_failure_does_not_grant_or_leave_pending(self):
        c = self.c
        with patch.object(b.tempfile, 'NamedTemporaryFile', side_effect=OSError('storage')):
            c.auto('prepare', *self.args, *c.window_args(False), reject=True)
        self.assertIsNone(b.writer_pending(c.binding))
        self.check(self.args, b.board_read(self.delta)[0])

    def test_malformed_body_blocked_before_creation(self):
        c = self.c
        event = b.board_read(self.delta)[0]
        for body in ('', '\ufeffx', ','.join(b.BOARD_FIELDS),
                     self.delta.read_text(encoding='utf-8-sig'), 'a,'*17 + 'b'):
            with self.assertRaises(ValueError):
                b._write_payload(c.root, 'A4:R4', event, body)
        self.assertFalse(list(c.root.glob('row-*.csv')))
