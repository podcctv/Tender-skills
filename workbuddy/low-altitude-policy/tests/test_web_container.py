"""An old web body now holds three embedded annexes. All documents and receipts are invented."""
import copy
import io
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import test_team_cli as cli
import test_web_role as one

b = one.b
sha = one.sha
NAMES = ('项目示例', '年度指标', '工作分工')


class SharedContainer(unittest.TestCase):
    def setUp(self):
        # Put the three sections into the HTML *before* staging and obtaining the original ticket.
        staged = cli.TeamCliTests.staged
        html = ('<html><body>' + ''.join(
            f'<section id="part{i}">附件{i}：{name}</section>'
            for i, name in enumerate(NAMES, 1)) + '</body></html>').encode()

        def seed(f):
            raw = cli.load(f.results)
            (f.folder/'evidence/main.html').write_bytes(html)
            raw['文件版本'][0].update(摘要值=sha(html), 大小=len(html))
            cli.save(f.results, raw)
            return staged(f)

        prior = self.prior = one.ChangedRole()
        self.addCleanup(prior.doCleanups)
        with patch.object(cli.TeamCliTests, 'staged', seed):
            prior.setUp()
        c = self.c = prior.scenario()
        f = c.fixture
        self.html = html
        self.assertEqual(c.key, sha(html))
        data = cli.load(f.results)
        data['文件版本'][0].update(应取附件数=3)
        self.annexes = [dict(prior.annex, 附件号=f'A{i}', 名称=name, 角色='网页内嵌',
                             附件标识=f'附件{i}：{name}', 定位=f'HTML 内嵌附件，锚点 #part{i}')
                        for i, name in enumerate(NAMES, 1)]
        data['附件'] = list(reversed(self.annexes))
        cli.save(f.results, data)
        self.original = f.results.read_bytes()
        self.receipt = prior.logs/'receipt.json'
        self.stage = prior.receipt['path']
        self.csv = str(c.folder/'另一份任务总表.csv').replace('/', '\\')
        # The unrelated upload is intentionally first. Keep the complete private activity feed.
        self.feed = {self.csv: dict(status='uploaded', nodeId='other-board', requestId='other-request', size=800),
                     self.stage: {k: v for k, v in prior.receipt.items() if k != 'path'}}
        cli.save(self.receipt, self.feed)
        self.raw = self.receipt.read_bytes()
        self.proof = {k: v for k, v in prior.proof.items() if k != '正文转附件已核'}

    def verify(self, **options):
        record = dict(self.proof, 原上传回执摘要=sha(self.receipt.read_bytes()), 共享载体已核=True,
                      内嵌清单摘要=self.mapping['内嵌清单摘要'])
        cli.save(self.prior.logs/'verify.json', {**record, **options})

    def prepare(self):
        view = self.c.call()
        advice, = view['网页转换核对']
        self.assertEqual((advice['建议代码'], advice['候选数']), ('WEB_CONVERSION_CHECK', 1), advice)
        recovery, = view['上传恢复']
        self.assertEqual(recovery['远端路径'], self.prior.web['远端路径'])
        role = self.mapping = recovery['角色映射']
        self.assertEqual(role['格式'], 'body-to-attachments-2')
        self.assertEqual(role['正文摘要'], self.prior.pdfsha)
        self.assertEqual(role['原摘要'], self.c.key)
        links = role['内嵌附件']
        self.assertEqual([r['附件标识'] for r in links], [r['附件标识'] for r in self.annexes])
        for key in ('定位摘要', '政策键'):
            self.assertEqual(len({r[key] for r in links}), 3)
        self.verify()

    def package(self):
        prior, c = self.prior, self.c
        verification = c.call('verify-web', *prior.isolate)
        self.assertEqual(verification['状态'], '转换凭据已核对')
        self.assertIs(verification['已隔离'], False)
        self.assertEqual(verification['内嵌附件数'], 3)
        self.assertEqual(verification['凭据摘要'], sha(self.raw))
        self.assertFalse(list(c.home.rglob('web-*.json')))
        isolated = c.call('isolate', *prior.isolate)
        self.assertEqual(c.call('isolate', *prior.isolate), isolated)
        self.assertFalse(isolated['已登记原件'])
        self.assertEqual(len(list(c.home.rglob('web-*.json'))), 1)
        self.assertEqual(c.call()['网页转换核对'][0]['建议代码'], 'WEB_PACKAGE_PENDING')
        c.fixture.team('--html-zip')
        docs = cli.load(c.fixture.manifest)['待核上传']
        self.assertEqual(len(docs), 2)
        self.pdf, self.zip = sorted(docs, key=lambda it: it['附件号'])
        self.assertEqual(self.zip['附件号'], 'A1')
        self.assertEqual(self.zip['文件名'], '附件_内嵌附件合页_' + c.key[:24] + '.html.zip')
        self.assertEqual(self.pdf['摘要值'], prior.pdfsha)

    def send(self, item, reject=False):
        prior, c = self.prior, self.c
        packed = bool(item['附件号'])
        if packed:
            c.candidate.update(原文链接=c.obj['原文链接'], 附件标识=prior.marker)
        else:
            c.candidate.pop('附件标识', None)
            c.candidate.update(原文链接=prior.pdfurl)
        args = ['--run', c.call()['运行号'], '--key', item['上传键']]
        upload = c.call('upload', *args, error=reject)
        if reject:
            return
        self.assertTrue(upload['允许上传'])
        self.assertIn('/国家/示例省/示例市/示例办法/', upload['远端路径'])
        body = (c.folder/upload['暂存路径']).read_bytes()
        target = dict(文件标识='html-zip' if packed else 'main-pdf', 已核=True,
                      摘要值=sha(body), 大小=len(body), 远端路径=upload['远端路径'])
        if packed:
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                self.assertEqual(archive.namelist(), ['source.html'])
                self.assertEqual(archive.read('source.html'), self.html)
            (prior.logs/'converted.zip').write_bytes(body)
            target['回读路径'] = 'logs/converted.zip'
        else:
            self.assertEqual(sha(body), prior.pdfsha)
        c.data['远端文件'].append(target)
        readback = c.call('settle', *args)
        doc = {**readback['回执'], **readback['索引草稿']}
        b._check_archive_doc(doc)
        c.data['索引'].append(doc)
        return doc

    def relocate(self):
        # Exercise the two independent directory snapshots and immutable event projection.
        c, logs = self.c, self.prior.logs
        sheet = c.folder/'live.csv'
        before = sheet.read_bytes()
        history = b.board_read(sheet)
        state = b._board_state(history, 'T-1')
        obs = cli.load(c.folder/'snap.json')
        obs['完整'] = True
        args = SimpleNamespace(sheet=sheet, table_id='T-1', out=None, old_snapshot=None, snapshot=logs/'before.json')
        cli.save(args.snapshot, obs)
        move, = b._relocate(args, state)['可迁移']
        self.assertEqual(move['文件标识'], 'node-x')
        self.assertIn('/国家/示例省/示例市/示例办法/正文_', move['新路径'])
        web = next(f for f in obs['远端文件'] if f['文件标识'] == 'node-x')
        (logs/'after.bin').write_bytes((c.folder/web['回读路径']).read_bytes())
        web.update(远端路径=move['新路径'], 回读路径='logs/after.bin')
        args.old_snapshot, args.snapshot = args.snapshot, logs/'after.json'
        cli.save(args.snapshot, obs)
        event = b._relocate(args, state)
        final = b._board_state([*history, event], 'T-1')
        self.assertEqual(final['索引头'], state['索引头'])
        self.assertEqual(final['迁移头'], event['记录号'])
        self.assertEqual(b._move_options(final['索引']), {})
        self.assertEqual(sheet.read_bytes(), before)
        self.assertEqual(b._board_state([*history, event], 'T-1'), final)
        self.assertEqual(b._move_options(state['索引']), {'node-x': move})
        return final

    def test_pdf_single_zip_then_directory_move_and_replay(self):
        self.prepare()
        c, prior = self.c, self.prior
        c.call('reopen', *prior.send, '--no-inflight', error=True)
        self.package()
        self.send(self.zip, reject=True)
        self.send(self.pdf)
        doc = self.send(self.zip)
        self.assertEqual(doc['网页派生']['角色映射'], self.mapping)
        self.assertEqual(doc['网页派生']['凭据摘要'], sha(self.raw))
        for secret in ('unique-request', 'other-request', 'other-board', str(c.folder), '#part1'):
            self.assertNotIn(secret, str(doc))
        # Discard local cache. Follow-up checks must work entirely from the public index.
        next(c.home.rglob('web-*.json')).unlink()
        for annex in self.annexes:
            c.candidate.update(附件标识=annex['附件标识'], 本轮实测=True, HTTP状态=200, 源摘要=c.key)
            view = c.call()
            self.assertEqual((view['未入索引'], view['上传恢复'], view['团队当前索引数']), ([], [], 2))
            self.assertEqual(view['判断'][0]['处置'], '复用')
            self.assertEqual(view['判断'][0]['文件标识'], 'html-zip')
        # Absence of a source probe is not proof of sameness. Recognize the third member
        # through its own public policy key, independently of by-hash physical reuse.
        third = {**c.candidate, '本轮实测': False}
        key = b.policy_key(third)
        index = {b.policy_key(record): record for record in c.data['索引']}
        self.assertNotIn(key, index)
        observation = b._team_choices([third], index, {})[key][1]
        self.assertEqual((observation['处置'], observation['文件标识']), ('待核变更', 'html-zip'))
        standalone = dict(文件标识='separate', 摘要值=sha(b'separate'), 附件标识=third['附件标识'])
        observed = b._team_choices([c.candidate], {**index, key: {**third, **standalone}}, {})[key][1]
        self.assertEqual(observed['处置'], '待核身份')
        final = self.relocate()
        projection, = [d for d in final['索引'] if '网页派生' in d]
        self.assertEqual(projection['网页派生']['角色映射'], self.mapping)
        for key in ('附件标识', '政策键', '定位摘要'):
            bad = copy.deepcopy(projection)
            links = bad['网页派生']['角色映射']['内嵌附件']
            links[2][key] = links[1][key]
            with self.assertRaises(ValueError):
                b._check_archive_doc(bad)
        self.assertEqual(c.fixture.results.read_bytes(), self.original)
        self.assertEqual(prior.ticket.read_bytes(), prior.before)
        self.assertEqual(self.receipt.read_bytes(), self.raw)

    def test_reject_duplicate_receipt_or_unverified_mapping(self):
        self.prepare()
        c, prior = self.c, self.prior
        # A path collision for any other member, even with the HTML suffix removed, blocks
        # verification. It cannot be treated as another independent upload from this ticket.
        recovery, = c.call()['上传恢复']
        path = next(p for p in recovery['成员候选路径'] if '/附件_工作分工_' in p)
        c.data['远端文件'].append(dict(prior.web, 文件标识='another-web', 远端路径=path.rsplit('.', 1)[0]))
        self.assertEqual(c.call()['网页转换核对'][0]['建议代码'], 'WEB_PATH_CONFLICT')
        c.call('verify-web', *prior.isolate, error=True)
        c.data['远端文件'].pop()
        for options in (dict(共享载体已核=False, 正文转附件已核=True), dict(内嵌清单摘要='a'*64)):
            self.verify(**options)
            c.call('isolate', *prior.isolate, error=True)
        for key in ('nodeId', 'requestId'):
            feed = copy.deepcopy(self.feed)
            feed[self.csv][key] = feed[self.stage][key]
            cli.save(self.receipt, feed)
            self.verify()
            c.call('isolate', *prior.isolate, error=True)
        self.receipt.write_bytes(self.raw)
        self.verify()
        data = cli.load(c.fixture.results)
        data['附件'][0]['定位'] += '（已修订）'
        cli.save(c.fixture.results, data)
        c.call('isolate', *prior.isolate, error=True)
        self.assertFalse(list(c.home.rglob('web-*.json')))
        self.assertEqual(prior.ticket.read_bytes(), prior.before)

    def test_reject_incomplete_or_ambiguous_annexes(self):
        c, prior = self.c, self.prior
        data = cli.load(c.fixture.results)
        for change in (dict(版本号='V2'), dict(公开归档=False), dict(状态='待核'), dict(可读性='不可读'),
                       dict(角色='独立下载', 定位='第11行'), dict(定位=self.annexes[0]['定位']),
                       dict(附件标识=self.annexes[0]['附件标识']), dict(链接='https://example.gov.cn/other.html')):
            with self.subTest(change=change):
                changed = copy.deepcopy(data)
                changed['附件'][0].update(change)
                cli.save(c.fixture.results, changed)
                view = c.call()
                self.assertFalse(any(v['建议代码']=='WEB_CONVERSION_CHECK' for v in view['网页转换核对']))
        self.assertFalse(list(c.home.rglob('web-*.json')))
        self.assertEqual(prior.ticket.read_bytes(), prior.before)
