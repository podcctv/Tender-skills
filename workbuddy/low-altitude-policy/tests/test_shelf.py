"""A directory inspection accepts proven unknown nodes, never a migration."""
import csv
from datetime import timedelta
import json
import unittest

import test_relocate as relocation

b=relocation.b
sha=relocation.sha


class ShelfTests(unittest.TestCase):
    def setUp(self):
        f=self.fixture=relocation.Relocate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.c=f.c
        self.out=self.c.root/'inspection'

    def bare(self,files):
        f=self.fixture
        data={k:self.c.binding[k] for k in ('目标','空间标识','根目录标识','表标识','子表标识')}
        b.write(f.old,dict(data,目录完整=True,完整=True,读取时间=self.c.now.isoformat(),
                         总表摘要=sha(self.c.sheet.read_bytes()),远端文件=files))

    def cmd(self):
        c=self.c
        c.auto_args('tick')  # Writes only synthetic input facts. Does not run the tick.
        return ['shelf','inspect','--workspace',c.work,'--table-id',c.table,'--facts',c.facts,
                '--sheet',c.sheet,'--snapshot',self.fixture.old,'--out',self.out]

    def edit(self,**changes):
        file=self.fixture.old
        file.write_text(json.dumps({**b.read(file),**changes}),encoding='utf8')

    def inspect(self):
        args=self.cmd()
        def inventory():
            return {p:(sha(p.read_bytes()),p.stat().st_mtime_ns)
                    for p in self.c.root.rglob('*') if p.is_file() and self.out not in p.parents}
        before=inventory()
        result=self.c.cli(*args)
        self.assertFalse(result['允许直接移动'] or result['已移动'] or result['总表已更改'])
        self.assertEqual(before,inventory())
        self.assertEqual(set(p.name for p in self.out.iterdir()),{'目录体检.csv','目录体检.json'})
        self.assertEqual(result,b.read(self.out/'目录体检.json'))
        with (self.out/'目录体检.csv').open(encoding='utf-8-sig') as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual(result['实物数'],len(rows))
        self.c.cli(*args,reject=True)
        return result,rows

    def test_known_policy_group_and_country_path(self):
        f=self.fixture
        f.register('private-uid',b'first')
        f.register('filetwo',b'annex',attachment='附件乙',current=True)
        f.capture()
        info,rows=self.inspect()
        self.assertEqual(info['分类'],{'旧目录已登记':1,'国家目录已登记':1})
        self.assertEqual((info['未入索引数'],info['旧标题目录数'],info['需先处理']),(0,1,[]))
        self.assertEqual((info['旧标题目录总数'],info['已登记旧标题目录数'],info['含未登记实物旧标题目录数']),(1,1,0))
        self.assertNotIn('private-uid',str(rows))
        self.assertNotIn(self.c.binding['目标'],str(rows))
        item=next(x for x in rows if x['分类']=='旧目录已登记')
        self.assertEqual(item['建议相对路径'],item['当前相对路径'].replace('市级/','国家/',1))
        self.assertTrue(item['建议相对路径'].startswith('国家/示例省/演示市/示例办法/'))
        self.assertIn('board relocate',info['下一步'])
        self.assertFalse(f.delta.exists())

    def test_unknown_web_is_visible_without_bypassing_relocate(self):
        f=self.fixture
        body=b'<html>converted node</html>'
        path=f.base/'logs/export.txt'
        path.write_bytes(body)
        self.bare([dict(文件标识='unknown-web',大小=len(body),摘要值=sha(body),已核=True,
                        远端路径=f.prefix+'正文_示例办法.html',节点类型='网页',回读路径='logs/export.txt')])
        info,rows=self.inspect()
        self.assertEqual((info['未入索引数'],info['旧标题目录数']),(1,0))
        self.assertEqual((info['旧标题目录总数'],info['已登记旧标题目录数'],info['含未登记实物旧标题目录数']),(1,0,1))
        self.assertEqual(rows[0]['分类'],'网页待核销')
        self.assertEqual(rows[0]['建议相对路径'],'')
        self.assertIn('网页待核销',info['需先处理'])
        self.assertTrue(any('执行中' in x for x in info['需先处理']))
        self.c.cli('board','relocate','--sheet',self.c.sheet,'--table-id',self.c.table,
                   '--snapshot',f.old,reject=True)
        self.assertEqual(body,path.read_bytes())
        self.assertFalse(f.delta.exists())

    def test_mixed_old_directories_count_overlapping_groups_once(self):
        f=self.fixture
        f.register('registered',b'primary')
        f.capture()
        files=b.read(f.old)['远端文件']
        other=f.prefix.replace('示例办法/','另一办法/')
        for uid,path in [('same',f.prefix+'附件一.pdf'),('other1',other+'正文.pdf'),
                         ('other2',other+'附件.pdf'),('new',b._archive_target(other+'补件.pdf'))]:
            files.append(dict(文件标识=uid,大小=len(uid),摘要值=sha(uid.encode()),已核=True,远端路径=path))
        self.edit(远端文件=files)
        info,rows=self.inspect()
        self.assertEqual((info['实物数'],info['未入索引数'],info['旧标题目录数']),(5,4,1))
        self.assertEqual((info['旧标题目录总数'],info['已登记旧标题目录数'],info['含未登记实物旧标题目录数']),(2,1,2))
        self.assertIn('未入索引',info['需先处理'])
        self.assertFalse(any(r['建议相对路径'] for r in rows if r['分类']=='未入索引'))
        self.c.cli('board','relocate','--sheet',self.c.sheet,'--table-id',self.c.table,
                   '--snapshot',f.old,reject=True)

    def test_web_readback_and_unknown_index_mismatch_fail_closed(self):
        f=self.fixture
        (f.base/'logs/export.txt').write_bytes(b'fake')
        unlisted=dict(文件标识='unexpected',大小=4,摘要值=sha(b'real'),已核=True,
                      远端路径=f.prefix+'item.html',节点类型='网页',回读路径='logs/export.txt')
        self.bare([unlisted])
        self.c.cli(*self.cmd(),reject=True)
        self.edit(远端文件=[{**unlisted,'回读路径':'../export.txt'}])
        self.c.cli(*self.cmd(),reject=True)
        self.assertFalse(self.out.exists())

    def test_verified_derivative_is_counted_once_as_physical_not_as_unlisted(self):
        f=self.fixture
        f.register('archive',b'<html>original</html>',current=True,web=True,old_web=True)
        f.capture()
        info,rows=self.inspect()
        self.assertEqual((info['实物数'],info['未入索引数'],info['旧标题目录数']),(2,0,1))
        self.assertEqual(info['分类'],{'旧目录已登记':1,'国家目录已登记':1})
        self.assertNotIn('网页待核销',str(rows))

    def test_unlisted_object_already_at_target_blocks_move(self):
        f=self.fixture
        f.register('one',b'primary')
        f.capture()
        files=b.read(f.old)['远端文件']
        files.append(dict(文件标识='two',大小=8,摘要值=sha(b'conflict'),已核=True,
                          远端路径=b._archive_target(files[0]['远端路径'])))
        self.edit(远端文件=files)
        info,rows=self.inspect()
        self.assertIn('目标路径冲突',info['需先处理'])
        self.assertEqual(info['未入索引数'],1)
        self.assertEqual(info['分类'],{'旧目录已登记':1,'未入索引':1})

    def test_reject_stale_or_partial_scope_and_wrong_identity(self):
        self.bare([])
        valid=b.read(self.fixture.old)
        for change in (dict(完整=False),dict(目录完整=False),dict(表标识='different'),
                       dict(根目录标识='other'),dict(子表标识='other'),dict(总表摘要='a'*64),dict(索引=[]),
                       dict(读取时间=(self.c.now-timedelta(minutes=5)).isoformat())):
            with self.subTest(change=change):
                self.edit(**{**valid,**change})
                self.c.cli(*self.cmd(),reject=True)
                self.assertFalse(self.out.exists())
        self.fixture.old.write_text(json.dumps(valid),encoding='utf8')
        args=self.cmd()
        facts=b.read(self.c.facts)
        self.c.facts.write_text(json.dumps({**facts,'用户UID':'another-user'}),encoding='utf8')
        self.c.cli(*args,reject=True)
        self.assertFalse(self.out.exists())

    def test_indexed_missing_original_cannot_be_counted_as_empty(self):
        f=self.fixture
        f.register('one',b'document')
        f.capture()
        self.edit(远端文件=[])
        self.c.cli(*self.cmd(),reject=True)
        self.assertFalse(self.out.exists())

    def test_directory_and_facts_matching_rollback_are_still_rejected(self):
        f=self.fixture
        f.register('one',b'document')
        f.capture()
        rows=b.board_read(self.c.sheet)
        rollback=self.c.root/'prior.csv'
        b.board_write(rollback,rows[:-1])
        self.c.sheet=rollback
        self.edit(总表摘要=sha(rollback.read_bytes()))
        self.c.cli(*self.cmd(),reject=True)
        self.assertFalse(self.out.exists())
