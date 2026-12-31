"""Exercise the owner CLI with synthetic snapshots and an isolated append-only table."""
import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import test_automation as fixture


b = fixture.batch


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Relocate(unittest.TestCase):
    def setUp(self):
        c = self.c = fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        c.now = datetime.now(timezone(timedelta(hours=8))).replace(microsecond=0)
        self.work = c.claim()
        self.base = c.work/'B'
        logs = self.base/'logs'
        logs.mkdir(parents=True)
        self.old, self.new = logs/'before.json', logs/'after.json'
        self.delta = self.base/'migration.csv'
        self.prefix = c.binding['目标']+'/市级/示例省/演示市/示例办法/'
        self.files = []
        self.downloads = {}
        self.snapshots = ['--old-snapshot', self.old, '--snapshot', self.new]

    def register(self, uid, body, attachment='', current=False, web=False, old_web=False, changed_role=False):
        c = self.c
        name = '附件_'+attachment if attachment else '正文_示例办法'
        old = self.prefix+name+'_'+sha(body)[:24]+('.html.zip' if web else '.pdf')
        path = b._archive_target(old) if current else old
        item = dict(文件标识=uid, 大小=len(body), 摘要值=sha(body), 远端路径=path, 已核=True)
        doc = dict(item, 标题='示例办法', 发文地区='示例省/演示市', 制发机关='示例局',
                   原文链接='https://example.gov.cn/demo.html', 本件文号='示例发〔2025〕1号')
        if attachment:
            doc['附件标识'] = '附件1：'+attachment
        if web:
            packed = b._html_bytes(body, '.html')
            exported = b'synthetic converted web node'
            item.update(大小=len(packed), 摘要值=sha(packed))
            derived = dict(文件标识='derived', 大小=len(exported), 摘要值=sha(exported), 远端路径=(old if old_web else path)[:-4])
            doc.update(封装格式='html-zip-v1', 封装大小=len(packed), 封装摘要=sha(packed),
                       网页派生=dict(derived, 凭据摘要=sha(b'independent proof')))
            if changed_role:
                original=self.prefix+'正文_示例办法_'+sha(body)[:24]+'.html'
                derived['远端路径']=original
                doc['网页派生'].update(远端路径=original,角色映射=dict(格式='body-to-attachment-1',
                    原正文路径=original,附件路径=path[:-4],附件标识=doc['附件标识'],政策键=b.policy_key(doc),
                    正文摘要=sha(b'official PDF'),原摘要=sha(body)))
            self.downloads.update({uid: packed, 'derived': exported})
            self.files.append(dict(derived, 节点类型='网页', 已核=True))
        self.files.append(item)
        evidence = self.base/(uid+'.json')
        b.write(evidence, doc)
        proposed = c.auto('queue', '--event', 'index', '--task', c.task, '--run', self.work['运行号'],
                          '--head', self.work['任务']['记录号'], '--data', evidence)
        c.append('--packet', c.packet(proposed, '登记'))

    def capture(self):
        c = self.c
        sent = c.deliver(self.work, 'submit')
        approved = self.base/'approved.csv'
        c.board('accept', '--task', c.task, '--head', sent['记录号'], '--human',
                '--comment', '示例验收', '--out', approved)
        c.append('--delta', approved, '--human')
        for snap in (self.old, self.new):
            files = []
            for source in self.files:
                f = dict(source)
                uid = f['文件标识']
                if snap == self.new:
                    f['远端路径'] = b._archive_target(f['远端路径']) or f['远端路径']
                if uid in self.downloads:
                    rel = 'logs/'+snap.stem+'-'+uid+('.txt' if uid == 'derived' else '.zip')
                    (self.base/rel).write_bytes(self.downloads[uid])
                    f['回读路径'] = rel
                files.append(f)
            data = {k: c.binding[k] for k in ('目标', '空间标识', '根目录标识', '表标识', '子表标识')}
            b.write(snap, dict(data, 目录完整=True, 完整=True, 读取时间=c.now.isoformat(),
                               总表摘要=sha(c.sheet.read_bytes()), 远端文件=files))
            c.now += timedelta(seconds=1)

    def reject(self, *flags):
        c = self.c
        c.cli('board', 'relocate', '--table-id', c.table, '--sheet', c.sheet, *self.snapshots,
              *flags, '--out', self.delta, reject=True)
        self.assertFalse(self.delta.exists())

    def stage(self):
        self.c.board('relocate', *self.snapshots, '--human', '--stopped', '--out', self.delta)
        event, = b.board_read(self.delta)
        self.assertEqual((event['类型'], event['动作']), ('迁移', '迁移'))

    def commit(self):
        c = self.c
        cmd = ['--delta', self.delta, '--human']
        grant = c.auto('prepare', *cmd, *self.snapshots, *c.window_args(False))
        self.assertEqual(b.writer_pending(c.binding), grant['记录号'])
        c.auto('prepare', *cmd, *self.snapshots, *c.window_args(False), reject=True)
        c.append(*cmd, prepared=grant)
        self.assertIsNone(b.writer_pending(c.binding))
        c.auto('prepare', *cmd, *self.snapshots, *c.window_args(False), reject=True)
        return b._board_state(b.board_read(c.sheet), c.table)

    def test_history_current_and_existing_target_preserve_original_ledger(self):
        c = self.c
        self.register('prior', b'previous version')
        self.register('latest', b'current version')
        self.register('annex', b'annex', attachment='附件甲', current=True)
        self.capture()
        before = c.sheet.read_bytes()
        state = b._board_state(b.board_read(c.sheet), c.table)
        preview = c.board('relocate', '--snapshot', self.old)
        self.assertEqual({x['文件标识'] for x in preview['可迁移']}, {'prior', 'latest'})
        for item in preview['可迁移']:
            self.assertEqual(item['新路径'], b._archive_target(item['原路径']))
            self.assertIn('/国家/示例省/演示市/示例办法/', item['新路径'])
        self.stage()
        self.assertEqual(before, c.sheet.read_bytes())
        final = self.commit()
        self.assertTrue(c.sheet.read_bytes().startswith(before))
        self.assertEqual(final['索引头'], state['索引头'])
        self.assertEqual({x['文件标识']: x['历史'] for x in final['索引']},
                         {'prior': True, 'latest': False, 'annex': False})
        self.assertEqual({r['远端路径'] for r in final['索引']},
                         {r['远端路径'] for r in b.read(self.new)['远端文件']})

    def test_requires_identity_approval_stopped_and_fresh_prepare_evidence(self):
        c = self.c
        self.register('primary', b'sample')
        self.capture()
        self.reject('--human')
        self.reject('--stopped')
        with patch.object(b, '_collab_home', return_value=(self.base, '1'*32)):
            self.reject('--stopped', '--human')
        self.stage()
        cmd = ['--delta', self.delta, '--human']
        c.auto('prepare', *cmd, *c.window_args(False), reject=True)
        modified = b.read(self.new)
        modified['远端文件'][0]['摘要值'] = sha(b'different')
        self.new.write_text(json.dumps(modified), encoding='utf8')
        c.auto('prepare', *cmd, *self.snapshots, *c.window_args(False), reject=True)
        self.assertIsNone(b.writer_pending(c.binding))

    def test_other_changes_or_incomplete_title_are_not_migrations(self):
        self.register('primary', b'sample')
        self.register('annex', b'annex', attachment='附件甲')
        self.capture()
        old = b.read(self.old)['远端文件']
        data = b.read(self.new)
        first, second = data['远端文件']
        variants = [[first], [first, old[1]], [first, second, dict(second, 文件标识='unknown',
                    远端路径=second['远端路径']+'.extra')]]
        for changed in (dict(文件标识='changed'), dict(摘要值=sha(b'changed')), dict(大小=999),
                        dict(远端路径=second['远端路径'].upper()), dict(远端路径=first['远端路径']+'.bak'),
                        dict(远端路径=first['远端路径'].replace('演示市', '另一市')), dict(已核=False)):
            variants.append([dict(first, **changed), second])
        cases = [dict(远端文件=v) for v in variants] + [
            dict(目录完整=False), dict(根目录标识='wrong'), dict(表标识='wrong'), dict(总表摘要='0'*64),
            dict(读取时间=(self.c.now-timedelta(days=1)).isoformat())]
        for change in cases:
            with self.subTest(change=change):
                self.new.write_text(json.dumps({**data, **change}), encoding='utf8')
                self.reject('--human', '--stopped')

    def test_independent_html_zip_readbacks_and_derivative(self):
        c = self.c
        body = b'<html>sample</html>'
        self.register('archive', body, web=True)
        self.capture()
        after = b.read(self.new)
        before = b.read(self.old)
        for i in range(2):
            forged = b.read(self.new)
            forged['远端文件'][i]['回读路径'] = before['远端文件'][i]['回读路径']
            self.new.write_text(json.dumps(forged), encoding='utf8')
            self.reject('--human', '--stopped')
            self.new.write_text(json.dumps(after), encoding='utf8')
        self.stage()
        doc, = self.commit()['索引']
        self.assertEqual(doc['摘要值'], sha(body))
        self.assertEqual(doc['封装摘要'], sha(self.downloads['archive']))
        self.assertEqual(doc['网页派生']['凭据摘要'], sha(b'independent proof'))
        self.assertEqual(doc['远端路径'], after['远端文件'][1]['远端路径'])
        self.assertEqual(doc['网页派生']['远端路径'], after['远端文件'][0]['远端路径'])
        self.assertEqual(c.board('show')['当前原件索引数'], 1)

    def test_unindexed_object_even_if_present_in_both_snapshots_blocks_preview_and_write(self):
        c = self.c
        self.register('primary', b'primary')
        self.capture()
        for path in (self.old, self.new):
            data = b.read(path)
            data['远端文件'].append(dict(文件标识='unknown', 大小=1, 摘要值=sha(b'q'), 已核=True,
                                          远端路径=self.prefix+'unknown.pdf'))
            path.write_text(json.dumps(data), encoding='utf8')
        c.cli('board', 'relocate', '--table-id', c.table, '--sheet', c.sheet,
              '--snapshot', self.old, reject=True)
        self.reject('--human', '--stopped')

    def test_one_complete_group_up_to_twenty_distinct_objects(self):
        def item(i):
            path = self.prefix+str(i)+'.pdf'
            return dict(文件标识=str(i), 原路径=path, 新路径=b._archive_target(path),
                        摘要值=sha(str(i).encode()), 大小=len(str(i)))
        moves = {str(i): item(i) for i in range(20)}
        self.assertEqual(len(b._move_group(moves, list(moves))), 20)
        moves['20'] = item(20)
        for keys in (list(moves), list(moves)[:20]):
            with self.assertRaises(ValueError):
                b._move_group(moves, keys)

    def test_only_unmoved_derivative_beside_new_original(self):
        self.register('zip-id', b'<p>test</p>', current=True, web=True, old_web=True)
        self.capture()
        preview = self.c.board('relocate', '--snapshot', self.old)
        self.assertEqual([x['文件标识'] for x in preview['可迁移']], ['derived'])
        self.stage()
        doc, = self.commit()['索引']
        self.assertEqual(doc['网页派生']['远端路径'], doc['远端路径'][:-4])
        self.assertEqual(doc['文件标识'], 'zip-id')

    def test_body_reclassified_as_attachment_preserves_original_transfer_path(self):
        self.register('pdf',b'official PDF',current=True)
        self.register('zip',b'original HTML',attachment='示例表',current=True,web=True,old_web=True,changed_role=True)
        self.capture()
        preview = self.c.board('relocate','--snapshot',self.old)
        self.assertEqual([x['文件标识'] for x in preview['可迁移']],['derived'])
        self.stage()
        docs=self.commit()['索引']
        self.assertEqual(len(docs),2)
        doc=next(d for d in docs if d['文件标识']=='zip')
        web=doc['网页派生']
        self.assertIn('/国家/',web['远端路径'])
        self.assertIn('/正文_',web['远端路径'])
        self.assertIn('/附件_',doc['远端路径'])
        self.assertEqual(web['角色映射']['原正文路径'],self.files[1]['远端路径'])
        b._check_archive_doc(doc)

    def test_country_city_county_and_district_do_not_get_class_folders(self):
        root = self.c.binding['目标']+'/'
        for old, new in [('国家级', '国家'), ('省级/示例省', '国家/示例省'),
                         ('市级/示例省/演示市', '国家/示例省/演示市'),
                         ('县级/示例省/演示市/演示县', '国家/示例省/演示市/演示县'),
                         ('县级/示例省/演示市/演示区', '国家/示例省/演示市/演示区'),
                         ('县级/北京市/演示区', '国家/北京市/演示区'),
                         ('功能区/示例省/演示市/演示新区', '国家/示例省/演示市/演示新区')]:
            end = '/市级政策汇编/附件_省级奖励.pdf'
            updated = b._archive_target(root+old+end)
            self.assertEqual(updated, root+new+end)
            self.assertEqual(b._archive_target(updated), '')
