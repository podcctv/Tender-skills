"""Synthetic byte checks and recovery, using only temporary local storage."""
import argparse
import errno
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import test_automation as fixture

b=fixture.batch


class Care(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.batch=self.root/'单独批次'
        self.folder=self.batch/'evidence'
        self.folder.mkdir(parents=True)
        self.src=self.root/'保留候选.txt'
        self.raw='虚构资料。'.encode()*100
        self.src.write_bytes(self.raw)
        self.body=self.folder/'正文.txt'
        self.dst=self.root/'隔离'
        self.facts=dict(大小=len(self.raw),摘要值=hashlib.sha256(self.raw).hexdigest())
        self.version=dict(self.facts,版本号='V001',原件路径=r'evidence\正文.txt')
        master=dict(主题='虚构',地区与检索组=[])
        self.scope=b.digest(master)
        b.write(self.batch/'plan.json',dict(master,范围号=self.scope))
        self.rows=dict(范围号=self.scope,文件版本=[self.version],附件=[],检索日志=[])
        self.save()

    def save(self):
        (self.batch/'results.json').write_text(json.dumps(self.rows),encoding='utf-8')

    def call(self,op,*args):
        parser=argparse.ArgumentParser()
        b._evidencecare_parser(parser.add_subparsers())
        tail=[] if op in ('demo','selftest') else ['--folder',self.batch]
        return b._evidencecare_run(parser.parse_args(['evidencecare',op,*map(str,tail+list(args))]))

    def inspect(self):
        return self.call('inspect','--candidate',self.src)

    def recover(self,token):
        return self.call('recover','--item',token,'--candidate',self.src,'--out',self.dst)

    def test_one_copy_and_no_overwrite(self):
        src=self.inspect()
        row=src['明细'][0]
        self.assertTrue(row['可隔离恢复'])
        self.assertNotIn('正文.txt',json.dumps(src,ensure_ascii=False))
        self.assertNotIn('保留候选',json.dumps(src,ensure_ascii=False))
        before=(self.batch/'results.json').read_bytes()
        done=self.recover(row['对象号'])
        self.assertEqual((self.dst/done['文件名']).read_bytes(),self.raw)
        self.assertEqual(b.read(self.dst/'隔离核对.json'),done)
        self.assertEqual(before,(self.batch/'results.json').read_bytes())
        self.assertFalse(done['允许上传'] or done['原批次已更改'] or self.body.exists())
        self.assertRaises(ValueError,self.recover,row['对象号'])
        self.assertFalse(self.body.exists())

    def test_hash_missing_wrong_size_content_and_shared_role_conflict(self):
        for overrides in (dict(摘要值=''),dict(大小=None),dict(大小=True),dict(大小=len(self.raw)+1),
                          dict(摘要值='b'*64),dict(原件路径='logs/old.txt')):
            self.rows['文件版本']=[dict(self.version,**overrides)]
            self.save()
            r=self.inspect()['明细'][0]
            self.assertFalse(r['可隔离恢复'])
            self.assertRaises(ValueError,self.recover,r['对象号'])
        self.rows['文件版本']=[self.version]
        self.rows['附件']=[dict(self.facts,附件号='A1',路径='evidence/正文.txt',摘要值='0'*64)]
        self.save()
        self.assertEqual(self.inspect()['代码统计'],{'EVIDENCE_CONFLICT':2})
        self.rows['附件']=[]
        self.save()
        self.body.write_bytes(b'changed')
        self.assertEqual(self.inspect()['代码统计'],{'EVIDENCE_HASH':1})
        self.body.write_bytes(b'')
        self.assertEqual(self.inspect()['代码统计'],{'EVIDENCE_EMPTY':1})
        self.assertFalse(self.dst.exists())

    def test_paths_blocked_without_reading_untrusted_components(self):
        for value in ('../保留候选.txt',str(self.src),'evidence/..\\outside','NUL','C:/tmp/file',
                      r'\\host\file','evidence/a:fork','evidence/sub/COM1.txt','evidence//f','evidence/./a'):
            self.version['原件路径']=value
            self.save()
            self.assertEqual(self.inspect()['代码统计'],{'EVIDENCE_UNSAFE_PATH':1})
        for dest in (self.batch/'out',self.folder/'out',self.root/'..'/'out'):
            self.assertRaises(ValueError,self.call,'inspect','--out',dest)

    def test_parent_links_and_hardlinks(self):
        try:
            self.body.symlink_to(self.src)
            alias=self.root/'alias'
            alias.symlink_to(self.batch,target_is_directory=True)
        except OSError:self.skipTest('Symlinks unavailable')
        self.assertEqual(self.inspect()['代码统计'],{'EVIDENCE_BLOCKED':1})
        self.assertRaises(ValueError,b._evidencecare_review,alias)
        self.assertRaises(ValueError,self.call,'inspect','--out',alias/'new')
        self.body.unlink()
        self.body.hardlink_to(self.src)
        self.assertEqual(self.inspect()['代码统计'],{'EVIDENCE_BLOCKED':1})

    def test_log_and_multiple_attachment_refs_do_not_merge(self):
        self.body.write_bytes(self.raw)
        self.rows['附件']=[dict(self.facts,路径='evidence/正文.txt',附件号='A'+str(i)) for i in range(3)]
        self.rows['检索日志']=[dict(证据='evidence/正文.txt',任务号='S1'),dict(任务号='S2',状态='未查')]
        self.save()
        (self.batch/'续查').mkdir()
        b.write(self.batch/'续查/任务进度.json',dict(范围号=self.scope,尝试记录={
            '检索日志:S1':[dict(记录号='TEST',证据='evidence/正文.txt',摘要值=self.facts['摘要值'])]}))
        b.write(self.batch/'栏目任务.json',dict(范围号=self.scope,子任务=[
            dict(任务号='S1',子任务号='C1',证据='evidence/分页.json')]))
        b.write(self.folder/'分页.json',dict(任务号='S1',子任务号='C1',页次记录=[
            dict(页码=1,快照='evidence/正文.txt',快照摘要=self.facts['摘要值'])]))
        res=self.call('inspect')
        self.assertEqual((res['引用数'],res['唯一相对路径数'],res['复用读取数']),(8,2,6))
        self.assertEqual((res['已核字节数'],res['待补依据数'],res['异常数']),(4,4,0))
        self.assertEqual(len({r['对象号'] for r in res['明细']}),8)
        self.assertEqual(res['代码统计'],dict(OK=4,HASH_ONLY=2,EVIDENCE_NO_HASH=2))

    def test_stale_inputs_and_explicit_recovery(self):
        token=self.inspect()['明细'][0]['对象号']
        self.src.write_bytes(b'changed')
        self.assertRaises(ValueError,self.recover,token)
        self.src.write_bytes(self.raw)
        self.body.write_bytes(self.raw)
        self.assertRaises(ValueError,self.recover,token)
        self.body.unlink()
        self.version.update(版本号='changed')
        self.save()
        self.assertRaises(ValueError,self.recover,token)
        self.assertFalse(self.dst.exists())
        self.assertEqual(self.call('inspect','--candidate',self.src,'--candidate',self.src)['可隔离恢复数'],0)
        self.rows.update(范围号='wrong')
        self.save()
        self.assertRaises(ValueError,self.inspect)

    def test_error_codes_and_denied_files(self):
        for err,code in [(OSError(errno.EBUSY,'busy'),'BUSY'),(OSError(errno.ELOOP,'loop'),'BLOCKED'),
                         (FileNotFoundError(),'MISSING'),(NotADirectoryError(),'PARENT'),
                         (PermissionError(),'DENIED'),(OSError(errno.ENAMETOOLONG,'name'),'LONG_PATH'),
                         (OSError(errno.EIO,'stream'),'IO')]:
            self.assertEqual(b._evidencecare_error(err),'EVIDENCE_'+code)
        self.body.write_bytes(self.raw)
        with patch.dict(b._evidencecare_asset.__globals__,_evidence_snapshot=lambda *a: (_ for _ in ()).throw(PermissionError())):
            self.assertEqual(self.inspect()['代码统计'],{'EVIDENCE_DENIED':1})

    def test_error_html_and_wrong_format(self):
        self.src.write_bytes(b'<title>403 Forbidden</title>')
        self.version.update(摘要值=hashlib.sha256(self.src.read_bytes()).hexdigest(),大小=self.src.stat().st_size)
        self.save()
        self.assertEqual(self.inspect()['候选状态'],['EVIDENCE_CONTENT'])
        self.src.write_bytes(self.raw)
        self.version.update(**self.facts,原件路径='evidence/missing.pdf')
        self.save()
        self.assertEqual(self.inspect()['可隔离恢复数'],0)
        self.assertRaises(ValueError,self.recover,self.inspect()['明细'][0]['对象号'])
        self.assertFalse(self.dst.exists())

    def test_demo_and_alternate_path(self):
        self.assertTrue(self.call('selftest')['离线通过'])
        self.assertTrue(self.call('demo','--out',self.dst)['虚构示例'])
        self.assertTrue(b.read(self.dst/'证据诊断.json')['虚构示例'])
        report=self.call('inspect','--relative','evidence/extra.pdf')
        self.assertEqual(report['代码统计'],{'EVIDENCE_MISSING':2})
        self.assertEqual(report['明细'][-1]['类别'],'指定路径')
