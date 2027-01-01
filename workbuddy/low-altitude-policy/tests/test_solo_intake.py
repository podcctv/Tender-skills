"""Rehearse owner-only PDF intake against a private client, simulated drive and one CSV."""
import json
import unittest
from datetime import timedelta
from pathlib import Path

import test_single_loop as fixture


class SoloIntake(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.SingleLoop()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start()
        self.c = f.c
        self.folder = f.folder
        self.live = self.folder / 'logs/live.csv'
        self.download = 'logs/download.pdf'
        f.order('优先归档', '--object', 'V002')
        view = self.c.auto('resume', '--run', f.run)
        self.assertTrue(view['允许开工'])
        self.assertEqual(view['先归档编号'], 'V002')

    def solo(self, step, *args, reject=False, version='V002'):
        f, c = self.f, self.c
        before = c.sheet.read_bytes()
        self.live.write_bytes(before)
        c.auto_args('resume')  # Obtain fresh facts only. Never silently change the current run.
        snapshot = {k:c.binding[k] for k in ('表标识', '空间标识', '根目录标识', '目标')}
        snapshot.update(读取时间=c.now.isoformat(), 总表摘要=fixture.sha(before), 目录完整=True, 远端文件=f.remote)
        (self.folder/'logs/team.json').write_text(json.dumps(snapshot), encoding='utf8')
        result = c.cli('solo', step, *f.local, '--version', version, '--workspace', c.work,
                       '--sheet', self.live, '--facts', c.facts, '--folder', self.folder,
                       '--snapshot', 'logs/team.json', *args, reject=reject)
        self.assertEqual(before, self.live.read_bytes())
        self.assertEqual(before, c.sheet.read_bytes())
        if not reject:
            for key in ('总表已更改', '允许直接写表', '整批验收'):
                self.assertIs(result[key], False)
            if step != 'authorize':
                self.assertIs(result['允许上传'], False)
        return result

    def upload_once(self, expected='补抓缺失'):
        plan = self.solo('plan')
        self.assertEqual(plan['查重结论'], expected)
        ticket = plan['查重运行号']
        permit = self.solo('authorize', '--ticket', ticket)
        self.assertTrue(permit['允许上传'])
        self.assertEqual(plan['远端路径'], permit['远端路径'])
        self.assertIn('/国家/示例省/演示市/演示归档办法/', permit['远端路径'])
        # External upload succeeds, but its reply is lost and the listing is not yet updated.
        self.drive = self.c.root/'drive.pdf'
        with self.drive.open('xb') as sink:
            sink.write((self.folder/permit['暂存路径']).read_bytes())
        self.assertEqual(fixture.sha(self.drive.read_bytes()), self.f.key)
        return ticket, permit

    def list_and_download(self, permit):
        path = self.folder/self.download
        path.write_bytes(self.drive.read_bytes())
        data = path.read_bytes()
        self.f.remote.append(dict(文件标识='remote-v002', 远端路径=permit['远端路径'],
                                 大小=len(data), 摘要值=fixture.sha(data), 已核=True))

    def index_and_verify(self, settled):
        c, f = self.c, self.f
        self.assertEqual(settled['状态'], '回执已核，待索引回读')
        self.assertEqual(settled['文件标识'], 'remote-v002')
        index = Path(settled['索引输入'])
        self.assertEqual(index.parent, self.folder/'logs')
        self.assertEqual(fixture.b.read(index)['摘要值'], f.key)
        queue = ['queue', *f.local, '--event', 'index', '--data', index]
        row = f.send('--packet', c.packet(c.auto(*queue), '登记'))
        self.assertEqual((row['类型'], row['状态']), ('原件', '已回读'))
        self.assertFalse(c.auto(*queue).get('待投递或核对'))
        self.assertTrue(c.auto('resume', '--run', f.run)['允许开工'])
        verified = self.solo('verify', '--download', self.download)
        self.assertEqual(verified['记录号'], row['记录号'])
        self.assertFalse(verified['可计本轮新增'])
        self.assertEqual((verified['索引数'], verified['实物回读数']), (1, 1))
        self.assertEqual((verified['未入索引数'], verified['待恢复数']), (0, 0))
        repeat = self.solo('plan')
        self.assertEqual(repeat['状态'], '已有同版索引，先复用并核对实物')
        self.assertNotIn('查重运行号', repeat)
        self.assertEqual(c.board('show')['当前原件索引数'], 1)
        self.assertEqual(sum(r['类型']=='原件' for r in fixture.b.board_read(c.sheet)), 1)
        self.assertEqual(len(f.remote), 1)
        latest = c.cli('order', 'show', '--task', c.task, '--sheet', c.sheet, '--table-id', c.table)
        stats = latest['任务'][0]['指令后同任务记录']
        self.assertEqual(stats['原件登记数'], 1)
        self.assertEqual(stats['原件记录号'], [row['记录号']])
        if verified['历史缺证数']:
            self.assertEqual(stats['异常代码统计']['ATTEMPT_GAP'], 1)

    def test_lost_reply_requires_original_ticket_and_final_readback(self):
        ticket, permit = self.upload_once()
        self.solo('authorize', '--ticket', ticket, reject=True)
        invisible = self.solo('plan')
        self.assertEqual(invisible['状态'], '先对账，禁止重传')
        self.assertNotIn('查重运行号', invisible)
        self.assertEqual((invisible['未入索引数'], invisible['待恢复数']), (0, 1))
        self.list_and_download(permit)
        found = self.solo('plan')
        self.assertEqual((found['未入索引数'], found['待恢复数']), (1, 1))
        self.assertEqual(found['原运行号'], ticket)
        self.solo('settle', '--ticket', '0'*32, '--download', self.download, reject=True)
        settled = self.solo('settle', '--ticket', found['原运行号'], '--download', self.download)
        self.solo('verify', '--download', self.download, reject=True)
        self.assertEqual(self.solo('plan')['原运行号'], ticket)
        self.index_and_verify(settled)
        self.solo('authorize', '--ticket', ticket, reject=True)

    def test_rejects_corrupted_readback_local_original_and_unverified_remote(self):
        ticket, permit = self.upload_once()
        self.list_and_download(permit)
        raw = self.drive.read_bytes()
        wrong = 'logs/wrong.pdf'
        (self.folder/wrong).write_bytes(raw[:-1]+b'X')
        for path in (wrong, 'evidence/V002.pdf', permit['暂存路径']):
            self.solo('settle', '--ticket', ticket, '--download', path, reject=True)
        prior = self.f.remote[0]
        for changes in ({'已核':False}, {'节点类型':'网页'}, {'大小':len(raw)+1}):
            with self.subTest(changes=changes):
                self.f.remote[0] = {**prior, **changes}
                self.solo('settle', '--ticket', ticket, '--download', self.download, reject=True)
        self.assertFalse(list((self.folder/'logs').glob('solo-index-*.json')))
        self.f.remote[0] = prior
        self.assertEqual(self.solo('plan')['原运行号'], ticket)
        self.index_and_verify(self.solo('settle', '--ticket', ticket, '--download', self.download))
        self.solo('verify', '--download', wrong, reject=True)
        self.f.remote[0]['文件标识'] = 'unrelated-node'
        self.solo('verify', '--download', self.download, reject=True)

    def test_new_directory_or_owner_order_invalidates_permission_request(self):
        first = self.solo('plan')
        self.c.now += timedelta(seconds=1)
        self.solo('authorize', '--ticket', first['查重运行号'], reject=True)
        second = self.solo('plan')
        self.f.order('暂停采集')
        self.solo('authorize', '--ticket', second['查重运行号'], reject=True)
        self.solo('plan', reject=True)
        self.f.order('恢复常规')
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        self.solo('authorize', '--ticket', second['查重运行号'], reject=True)
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))
        self.assertEqual(self.solo('plan')['查重结论'], '补抓缺失')

    def make_unrelated_gap(self):
        # Recreate a historical search attempt from before immutable archiving.
        self.f.record_attempt('受阻', 'SOURCE_BLOCKED')
        progress = self.folder/'续查/任务进度.json'
        journal = fixture.b.read(progress)
        entry, = journal['尝试记录']['检索日志:S0001']
        saved = fixture.b._evidencecare_slot(self.folder, journal['范围号'], entry['摘要值'])
        saved.rename(self.c.root/'unavailable.old')
        (self.folder/entry['证据']).write_bytes(b'subsequent fetch')
        return progress

    def test_unrelated_gap_allows_only_directed_single_doc_and_remains_unresolved(self):
        f, c = self.f, self.c
        progress = self.make_unrelated_gap()
        original = progress.read_bytes()
        limited = c.auto('resume', '--run', f.run)
        self.assertTrue(limited['允许开工'])
        self.assertTrue(limited['仅限指定操作'])
        self.assertFalse(limited['允许提交'])
        self.assertEqual(limited['历史缺证数'], 1)
        self.assertEqual(limited['限定原件摘要'], f.key)
        self.assertEqual(limited['历史缺证'][0]['代码'], 'EVIDENCE_HASH')
        warning, = fixture.test_incidents.matching(limited, 'ATTEMPT_GAP')
        row = f.send('--packet', Path(warning['文件']))
        self.assertEqual(row['类型'], '异常')
        self.assertFalse(fixture.test_incidents.matching(c.auto('resume', '--run', f.run), 'ATTEMPT_GAP'))
        self.solo('plan', version='V003', reject=True)
        normal = f.collab('plan')
        c.cli('team', self.folder, '--workspace', c.work)
        f.collab('upload', '--run', normal['运行号'], '--key', f.key, reject=True)
        ticket, permit = self.upload_once()
        self.list_and_download(permit)
        settled = self.solo('settle', '--ticket', ticket, '--download', self.download)
        fake = self.folder/'logs/repackaged.json'
        fake.write_bytes(Path(settled['索引输入']).read_bytes())
        c.auto('queue', *f.local, '--event', 'index', '--data', fake, reject=True)
        self.index_and_verify(settled)
        self.assertEqual(progress.read_bytes(), original)
        final = c.auto('resume', '--run', f.run)
        self.assertEqual(final['历史缺证数'], 1)
        self.assertFalse(final['允许提交'])
        c.auto('queue', *f.local, '--event', 'submit', reject=True)

    def test_without_owner_order_history_gap_stops_routine_capture(self):
        self.f.order('恢复常规')
        self.make_unrelated_gap()
        view = self.c.auto('resume', '--run', self.f.run)
        self.assertFalse(view['允许开工'])
        self.assertEqual(view['历史缺证数'], 1)
        self.solo('plan', reject=True)
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))

    def test_same_digest_gap_is_not_independent(self):
        f, c = self.f, self.c
        other = 'evidence/legacy-copy.pdf'
        (self.folder/other).write_bytes((self.folder/'evidence/V002.pdf').read_bytes())
        scope = fixture.b.read(self.folder/'plan.json')['范围号']
        item = dict(编号='检索日志:S0001', 方法='政务公开栏目', 网址='https://example.gov.cn/columns',
                    证据=other, 结果='进展', 原因='已核第一页', 下一步='继续核对目录')
        fixture.b.write(self.folder/'logs/prior.json', dict(范围号=scope, 记录=[item]))
        c.cli('next', self.folder, '--record', 'logs/prior.json')
        c.auto('checkpoint', *f.local, '--folder', self.folder)
        fixture.b._evidencecare_slot(self.folder, scope, f.key).rename(c.root/'unavailable.pdf')
        (self.folder/other).unlink()
        view = c.auto('resume', '--run', f.run)
        self.assertEqual(view['历史缺证数'], 1)
        self.assertEqual(view['历史缺证'][0]['代码'], 'EVIDENCE_MISSING')
        self.assertFalse(view['允许开工'])
        self.solo('plan', reject=True)
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))

    def test_rejects_unapproved_or_unverified_pdf(self):
        source = self.folder/'results.json'
        initial = source.read_bytes()
        for changes in ({'状态':'待核'}, {'公开归档':False}, {'原件定位':''}):
            with self.subTest(changes=changes):
                data = json.loads(initial)
                data['文件版本'][0].update(changes)
                source.write_text(json.dumps(data), encoding='utf8')
                self.solo('plan', reject=True)
        data = json.loads(initial)
        data['文件版本'].append({**data['文件版本'][0], '版本号':'V003', '文件号':'F003', '公开归档':False})
        source.write_text(json.dumps(data), encoding='utf8')
        self.solo('plan', reject=True)
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))

    def test_enable_team_inbox_rejects_existing_solo_plan(self):
        ticket = self.solo('plan')['查重运行号']
        c = self.c
        c.observation.update(收件目录=c.binding['目标']+'/协作收件', 收件目录标识='inbox-demo',
                             收件目录唯一=True, 可投递=True)
        self.assertTrue(c.auto('bind')['多人协作'])
        self.solo('authorize', '--ticket', ticket, reject=True)
        self.solo('plan', reject=True)
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))

    def fetched_on_this_device(self, relative='evidence/V002.pdf'):
        f = self.f
        first = f.collab('plan')
        args = ['--run', first['运行号'], '--key', first['判断'][0]['政策键']]
        self.assertEqual(f.collab('take', *args)['状态'], '获准')
        self.assertEqual(f.collab('confirm', *args)['状态'], '获准')
        self.assertEqual(f.collab('done', *args, '--file', relative)['状态'], '已释放')
        pending, = (self.c.root/'profile').rglob('pending-*.json')
        self.assertEqual(fixture.b.read(pending)['原件'], str(self.folder/relative))
        self.assertEqual(f.collab('plan')['判断'][0]['处置'], '本机已取待归档')
        return pending

    def test_local_fetch_is_reused_for_intake_without_a_second_download(self):
        pending = self.fetched_on_this_device()
        before = pending.read_bytes()
        ticket, permit = self.upload_once('本机已取待归档')
        self.assertEqual(before, pending.read_bytes())
        self.list_and_download(permit)
        self.index_and_verify(self.solo('settle', '--ticket', ticket, '--download', self.download))

    def test_pending_wrong_path_cannot_authorize_identical_bytes(self):
        alternate = 'evidence/other.pdf'
        (self.folder/alternate).write_bytes((self.folder/'evidence/V002.pdf').read_bytes())
        pending = self.fetched_on_this_device(alternate)
        before = pending.read_bytes()
        self.solo('plan', reject=True)
        self.assertEqual(before, pending.read_bytes())
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))

    def test_pending_digest_change_between_plan_and_authorize_is_rejected(self):
        pending = self.fetched_on_this_device()
        prior = self.solo('plan')
        record = fixture.b.read(pending)
        record['摘要值'] = fixture.sha(b'different-file')
        pending.write_text(json.dumps(record), encoding='utf8')
        self.solo('authorize', '--ticket', prior['查重运行号'], reject=True)
        self.solo('plan', reject=True)
        self.assertEqual(fixture.b.read(pending), record)
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))

    def test_pending_removed_after_plan_invalidates_original_ticket(self):
        pending = self.fetched_on_this_device()
        prior = self.solo('plan')
        pending.rename(self.c.root/'unavailable-pending.json')
        self.solo('authorize', '--ticket', prior['查重运行号'], reject=True)
        self.assertFalse(pending.exists())
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))
