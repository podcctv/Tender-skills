"""Local-only journal recovery. No synthetic attempt is ever a real archive grant."""
import argparse
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_automation import batch as b


class AttemptVault(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.folder=self.home/'sample'
        b.plan(argparse.Namespace(region=['浙江省/绍兴市'],group=['Q-B02'],exact_region=True,
            start='2024-01-01',as_of='2026-12-31',mode='topic',topic='虚构测试',out=self.folder))
        self.plan=b.read(self.folder/'plan.json')
        self.data=b.read(self.folder/'results.json')
        self.journal=self.folder/'续查'/'任务进度.json'
        self.vault=self.folder/'续查'/'尝试留存'
        self.source=self.folder/'probe.html'
        self.key='检索日志:S0001'

    def visit(self,raw,seq=1):
        self.source.write_bytes(raw)
        item=dict(编号=self.key,网址='https://example.org/review',证据=self.source.name,
                  方法='检索',原因='虚构记录'+str(seq),结果='进展',下一步='补查')
        feed=self.folder/'input.json'
        feed.write_text(json.dumps(dict(范围号=self.plan['范围号'],记录=[item])),encoding='utf8')
        b.next_batch(self.folder,self.plan,self.data,b.audit(self.plan,self.data,self.folder),record=feed.name)
        return b.read(self.journal)['尝试记录'][self.key][-1]

    def prior(self):
        # Use a second disposable snapshot to model a pre-1.17 journal without historical pins.
        target=self.home/'legacy'
        shutil.copytree(self.folder,target,ignore=shutil.ignore_patterns('尝试留存'))
        self.folder=target
        self.journal=target/'续查'/'任务进度.json'
        self.source=target/'probe.html'
        self.vault=target/'续查'/'尝试留存'

    def checks(self):
        frozen,last=b.check_baseline(self.folder,self.plan)
        b._batch_history(self.folder,dict(地区='浙江省/绍兴市'),self.plan,last,
                         b.audit(self.plan,self.data,self.folder),frozen)

    def cli(self,*args):
        parser=argparse.ArgumentParser()
        b._evidencecare_parser(parser.add_subparsers())
        return b._evidencecare_run(parser.parse_args(
            ['evidencecare','archive','--folder',str(self.folder),*map(str,args)]))

    def untouched(self):
        return {p:p.read_bytes() for p in self.folder.rglob('*') if p.is_file() and self.vault not in p.parents}

    def test_two_versions_and_duplicate_no_rewrite(self):
        item1=self.visit(b'one')
        first=b._evidencecare_pin(self.folder,item1)
        timestamp=first.stat().st_mtime_ns
        item2=self.visit(b'two')
        repeated=self.visit(b'two',seq=2)
        self.assertNotEqual(item2['记录号'],repeated['记录号'])
        self.assertTrue(all(b._evidencecare_match(self.folder,m) for m in (item1,item2,repeated)))
        self.assertEqual(first.read_bytes(),b'one')
        self.assertEqual(first.stat().st_mtime_ns,timestamp)
        self.assertEqual(self.source.read_bytes(),b'two')
        self.assertEqual(len(list(self.vault.rglob('*.bin'))),2)
        self.checks()
        self.assertEqual(b._efficiency_snapshot(self.folder)['已留尝试数'],3)
        self.assertEqual(b._evidencecare_review(self.folder)['代码统计'],{'EVIDENCE_CONFLICT':3})
        self.assertEqual(self.cli()['新增保全数'],0)

    def test_explicit_old_copy_required(self):
        one=self.visit(b'old')
        self.visit(b'new')
        self.prior()
        raw=self.untouched()
        self.assertRaises(ValueError,self.checks)
        self.assertRaises(ValueError,b._efficiency_snapshot,self.folder)
        result=b._evidencecare_attempts(self.folder)
        self.assertEqual(result['缺口数'],1)
        self.assertEqual(result['缺口'][0]['记录号'],one['记录号'])
        self.assertEqual(result['缺口'][0]['摘要值'],hashlib.sha256(b'old').hexdigest())
        self.assertFalse(self.vault.exists())
        other=self.home/'copy.html'
        other.write_bytes(b'bad')
        res=self.cli('--candidate',other,'--preview')
        self.assertFalse(res['全部匹配'] or self.vault.exists())
        other.write_bytes(b'old')
        result=self.cli('--candidate',other,'--out',self.home/'review')
        self.assertEqual(result,b.read(self.home/'review'/'尝试保全.json'))
        self.assertEqual((result['新增保全数'],result['已保全数'],result['缺口数']),(2,2,0))
        self.assertTrue(b._evidencecare_attempts(self.folder)['全部匹配'])
        self.assertFalse(result['允许上传'] or result['允许自动结案'])
        self.assertNotIn('probe.html',json.dumps(result))
        self.assertNotIn(str(self.folder),json.dumps(result))
        self.checks()
        self.assertEqual(b._efficiency_snapshot(self.folder)['已留尝试数'],2)
        self.assertEqual(self.untouched(),raw)
        self.assertEqual(self.cli()['新增保全数'],0)

    def test_partial_fill_does_not_erase_deficit(self):
        item1=self.visit(b'first')
        item2=self.visit(b'second')
        self.visit(b'final')
        self.prior()
        backup=self.home/'backup'
        backup.write_bytes(b'second')
        status=self.cli('--candidate',backup)
        self.assertEqual((status['尝试数'],status['已保全数'],status['缺口数']),(3,2,1))
        self.assertFalse(status['全部匹配'] or b._evidencecare_match(self.folder,item1))
        self.assertTrue(b._evidencecare_match(self.folder,item2))
        self.assertRaises(ValueError,self.checks)
        self.assertRaises(ValueError,b._efficiency_snapshot,self.folder)

    def test_corrupt_pin_not_overwritten(self):
        one=self.visit(b'first')
        path=b._evidencecare_pin(self.folder,one)
        path.write_bytes(b'broken')
        self.assertFalse(b._evidencecare_match(self.folder,one))
        self.assertRaises(ValueError,b._evidencecare_pin,self.folder,one)
        self.source.write_bytes(b'second')
        self.assertFalse(b._evidencecare_match(self.folder,one))
        self.assertRaises(ValueError,self.checks)
        self.assertEqual(self.cli()['缺口'][0]['代码'],'EVIDENCE_VAULT_CONFLICT')
        self.assertEqual(path.read_bytes(),b'broken')

    def test_unsafe_sources_cannot_be_pinned(self):
        item=self.visit(b'test')
        self.prior()
        for name in ('../probe.html','/temp/probe.html','C:/probe.html','NUL','续查/尝试留存/other.bin'):
            bad={k:v for k,v in item.items() if k not in ('记录号','登记时间')}
            bad.update(证据=name)
            bad['记录号']=b.digest(bad)
            self.assertFalse(b._evidencecare_match(self.folder,bad))
            self.assertRaises(ValueError,b._evidencecare_pin,self.folder,bad)
        self.assertFalse(self.vault.exists())
        self.assertRaises(ValueError,self.cli,'--out',self.folder/'invalid')
        self.assertFalse(self.vault.exists())

    def test_journal_or_views_changed(self):
        self.visit(b'raw')
        self.prior()
        data=b.read(self.journal)
        data['尝试记录'][self.key][0]['摘要值']='0'*64
        self.journal.write_text(json.dumps(data),encoding='utf-8')
        self.assertRaises(ValueError,self.cli)
        self.assertFalse(self.vault.exists())

    def test_links_blocked(self):
        item=self.visit(b'canonical')
        self.prior()
        other=self.home/'other'
        other.mkdir()
        try:self.vault.symlink_to(other,target_is_directory=True)
        except OSError:self.skipTest('Symlinks unavailable')
        self.assertRaises(ValueError,b._evidencecare_pin,self.folder,item)
        self.assertEqual(self.cli()['缺口数'],1)
        self.assertFalse(list(other.iterdir()))
        self.vault.unlink()
        alias=other/'other.html'
        alias.hardlink_to(self.source)
        self.assertRaises(ValueError,self.cli,'--candidate',alias)
        self.assertFalse(self.vault.exists())
        self.assertFalse(b._evidencecare_match(self.folder,item))
