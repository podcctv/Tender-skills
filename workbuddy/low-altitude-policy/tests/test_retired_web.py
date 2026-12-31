"""Owner-deleted derivative after verified isolation. No network or live document."""
import copy
import io
import unittest
import zipfile
from types import SimpleNamespace

import test_team_cli as cli
import test_web_container as shared

b = shared.b
sha = shared.sha


class RetiredWeb(unittest.TestCase):
    def setUp(self):
        f = self.f = shared.SharedContainer()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.prepare()
        f.package()
        self.c = c = f.c
        self.logs = logs = f.prior.logs
        self.pdf = f.send(f.pdf)
        self.web = c.data['远端文件'].pop(0)
        self.assertEqual(self.web['文件标识'], 'node-x')
        self.note = next(c.home.rglob('web-*.json'))
        self.saved = {path: path.read_bytes() for path in [
            f.prior.ticket, f.prior.stage, f.receipt, self.note, logs/'verify.json', c.fixture.results]}
        (logs/'pdf.bin').write_bytes((c.folder/'evidence/main.pdf').read_bytes())
        c.candidate.update(原文链接=c.obj['原文链接'], 附件标识=f.prior.marker)
        self.flags = ['--human', '--no-inflight', '--retirement', 'logs/owner.json']
        self.refresh()

    def refresh(self, **changes):
        c = self.c
        view = c.call()
        fields = dict(表标识='T-1', 任务号='one', 领取记录=c.events[2]['记录号'], 原摘要=c.key,
                      文件标识='node-x', 原核验='logs/verify.json', 历史导出='logs/web.bin',
                      原上传回执='logs/receipt.json', PDF回读='logs/pdf.bin',
                      目录摘要=sha((c.folder/'snap.json').read_bytes()), 读取时间=c.now.isoformat(),
                      负责人确认='本人已删除该隔离网页，仅续办国家目录合页归档')
        cli.save(self.logs/'owner.json', {**fields, **changes})
        return view

    def reject(self):
        self.c.call('verify-retired', *self.flags, error=True)

    def test_no_auto_deletion_or_release(self):
        f, c = self.f, self.c
        advice, = c.call()['网页转换核对']
        self.assertEqual(advice['建议代码'], 'WEB_ISOLATION_MISSING')
        self.assertEqual(advice['候选数'], 0)
        c.call('reopen', *f.prior.send, '--no-inflight', error=True)
        c.call('verify-retired', *self.flags[1:], error=True)
        c.call('verify-retired', '--human', *self.flags[2:], error=True)
        c.call('verify-retired', error=True)
        c.call('upload', '--run', c.call()['运行号'], '--key', f.zip['上传键'], error=True)
        c.call('reopen', *f.prior.send, *self.flags, error=True)
        for change in [dict(负责人确认=True), dict(表标识='other'), dict(任务号='other'),
                       dict(领取记录=c.events[1]['记录号']), dict(文件标识='missing'),
                       dict(读取时间='2001-01-01T00:00:00+08:00'), dict(目录摘要='f'*64),
                       dict(历史导出='logs/receipt.json'), dict(PDF回读='logs/web.bin'),
                       dict(原上传回执='logs/web.bin'), dict(原核验='logs/owner.json')]:
            self.refresh(**change)
            self.reject()
        self.refresh()
        self.note.unlink()
        self.reject()
        c.call('reopen', *f.prior.send, '--no-inflight', error=True)
        self.assertEqual(f.prior.ticket.read_bytes(), f.prior.before)

    def test_reject_conflicts_and_changed_material(self):
        c, f = self.c, self.f
        for item in [self.web, dict(self.web, 文件标识='changed'),
                     dict(self.web, 远端路径=self.web['远端路径']+'1', 文件标识='dup'),
                     dict(self.web, 文件标识='other', 远端路径=self.web['远端路径'].rsplit('.', 1)[0])]:
            c.data['远端文件'].append(item)
            self.refresh()
            self.reject()
            c.data['远端文件'].pop()
        self.refresh()
        for path in [f.receipt, self.logs/'web.bin', self.logs/'pdf.bin', f.prior.stage]:
            old = path.read_bytes()
            path.write_bytes(old+b' ')
            self.reject()
            path.write_bytes(old)
        f.verify(原传输已结束=False)
        self.reject()
        f.verify()
        results = cli.load(c.fixture.results)
        results['附件'][1]['定位'] += '另一个位置'
        cli.save(c.fixture.results, results)
        self.reject()
        c.fixture.results.write_bytes(f.original)
        self.assertEqual(c.call('verify-retired', *self.flags)['状态'], '已核对负责人撤下记录')

    def test_single_zip_receipt_after_restart_replay_and_reappearance(self):
        c, f = self.c, self.f
        report = c.call('verify-retired', *self.flags)
        self.assertFalse(report['允许上传'])
        self.assertEqual(report['内嵌附件数'], 3)
        self.assertEqual(report['封装上传键'], f.zip['上传键'])
        plan = c.call('plan', *self.flags)
        self.assertEqual(plan['网页转换核对'][0]['建议代码'], 'WEB_PACKAGE_PENDING')
        self.assertEqual(plan['网页转换核对'][0]['候选数'], 0)
        args = ['--run', plan['运行号'], '--key', f.zip['上传键']]
        c.call('upload', '--run', plan['运行号'], '--key', self.pdf['摘要值'], *self.flags, error=True)
        upload = c.call('upload', *args, *self.flags)
        self.assertTrue(upload['允许上传'])
        c.call('upload', *args, *self.flags, error=True)
        raw = (c.folder/upload['暂存路径']).read_bytes()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(archive.namelist(), ['source.html'])
            self.assertEqual(archive.read('source.html'), f.html)
        (self.logs/'archive.zip').write_bytes(raw)
        c.data['远端文件'].append(dict(文件标识='bundle', 已核=True, 大小=len(raw), 摘要值=sha(raw),
                                  远端路径=upload['远端路径'], 回读路径='logs/archive.zip'))
        c.call('settle', *args, *self.flags, error=True)  # stale snapshot
        self.refresh()
        c.call('settle', *args, error=True)
        c.call('upload', *args, *self.flags, error=True)
        c.call('settle', '--run', 'c'*32, '--key', f.zip['上传键'], *self.flags, error=True)
        result = c.call('settle', *args, *self.flags)
        self.assertEqual(result['状态'], '已核')
        doc = {**result['回执'], **result['索引草稿']}
        self.assertEqual(doc['网页派生']['角色映射'], f.mapping)
        self.assertEqual(doc['网页派生']['历史处置']['主件标识'], 'main-pdf')
        self.assertEqual(doc['摘要值'], c.key)
        self.assertEqual(doc['封装摘要'], sha(raw))
        for secret in ['logs/', str(c.folder), 'unique-request', f.prior.send[1], 'owner.json']:
            self.assertNotIn(secret, str(doc))
        c.data['索引'].append(doc)
        for annex in f.annexes:
            c.candidate.update(附件标识=annex['附件标识'], HTTP状态=200, 本轮实测=True, 源摘要=c.key)
            again = c.call()
            self.assertEqual((again['上传恢复'], again['未入索引'], again['团队当前索引数']), ([], [], 2))
            self.assertEqual(again['判断'][0]['处置'], '复用')
        self.assertEqual(b._move_options(c.data['索引']), {})
        self.assertEqual([ref['文件标识'] for ref in b._physical_refs(doc)], ['bundle'])
        sheet = c.folder/'live.csv'
        history = b.board_read(sheet)
        state = b._board_state(history, 'T-1')
        snap = self.logs/'tree.json'
        cli.save(snap, {**cli.load(c.folder/'snap.json'), '完整': True})
        args = SimpleNamespace(sheet=sheet, table_id='T-1', snapshot=snap, old_snapshot=None, out=None)
        self.assertEqual(b._relocate(args, state)['可迁移'], [])
        self.assertEqual(len(b._move_snapshot(snap, args, state, inventory=True)[0]), 2)
        for field in ['任务号', '轮次', '隔离摘要', '主件标识']:
            bad = copy.deepcopy(doc)
            bad['网页派生']['历史处置'][field] = '8'*64
            c.data['索引'][-1] = bad
            c.call(error=True)
        c.data['索引'][-1] = doc
        for path, content in self.saved.items():
            self.assertEqual(path.read_bytes(), content)
        self.note.unlink()
        self.assertEqual(c.call()['上传恢复'], [])
        c.data['远端文件'].append(self.web)
        c.call(error=True)
        c.data['远端文件'].pop()
        c.data['远端文件'].pop()
        c.call(error=True)
