"""Private fixtures for independent-PDF admission. No uploads, accounts or hosted files."""
import hashlib
import json
import unittest
from unittest.mock import patch

import test_attemptvault as vault

b=vault.b


class Selection(unittest.TestCase):
    def setUp(self):
        f=self.f=vault.AttemptVault()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.root=f.folder
        self.job={'地区':f.plan['地区与检索组'][0]['地区']}
        (self.root/'evidence').mkdir()

    def add(self,n,**changes):
        name=f'evidence/sample-{n}.pdf'
        raw=f'%PDF-1.7\n{n} 0 obj\n<<>>\nendobj\n%%EOF'.encode()
        (self.root/name).write_bytes(raw)
        row=dict(版本号=f'V{n:03}',发文地区=self.job['地区'],发文层级='市级',标题=f'演练第{n}号办法',
                 制发机关='演练机关',本件文号=f'虚构〔2025〕{n}号',原文链接=f'https://example.gov.cn/sample{n}.pdf',
                 公开归档=True,正文='完整',状态='现行有效',原件路径=name,原件定位='第一页',
                 大小=len(raw),摘要值=hashlib.sha256(raw).hexdigest())
        row.update(changes)
        self.f.data['文件版本'].append(row)
        return row

    def save(self):
        (self.root/'results.json').write_text(json.dumps(self.f.data),encoding='utf8')

    def scan(self,gaps=()):
        self.save()
        before=self.f.untouched()
        got=b._selection_scan(self.root,self.job,gaps)
        self.assertEqual(self.f.untouched(),before)
        for doc in got:
            if doc['状态']!='合格':
                self.assertEqual(set(doc),{'版本号','代码','原因','状态'})
        ids=[d['版本号'] for d in got]
        self.assertEqual(ids,sorted(set(ids)))
        return {d['版本号']:d for d in got}

    def test_broken_neighbors_and_html_do_not_erase_the_independent_candidate(self):
        row=self.add(10)
        self.add(2,公开归档='true')
        self.add(3,正文='摘要')
        self.add(4,状态='待核')
        self.add(5,原件定位='待补')
        self.add(6,原件路径='evidence/page.html')
        self.add(7,发文地区='浙江省')
        self.add(8,原件定位='政府公报 第四期 第4页')
        self.add(9,制发机关=['bad'])
        self.add(11,原件路径='evidence/missing.pdf')
        self.add(12,原文链接='https://example.gov.cn/sample?secret=test-private-text')
        self.add(13,原件路径='../sample.pdf')
        self.add(14,发文层级=['市级'])
        self.add(15,版本号='bad/secret')
        self.add(16,版本号=['private'])
        docs=self.scan()
        self.assertEqual([d['版本号'] for d in docs.values() if d['状态']=='合格'],['V010'])
        self.assertEqual([d['版本号'] for d in docs.values() if d['状态']=='跳过'],['V006','V007'])
        self.assertNotIn('private',json.dumps(docs))
        obj,identity=b._solo_doc(self.root,self.job,'V010')
        self.assertEqual(docs['V010']['政策键'],b.policy_key(row))
        self.assertEqual((docs['V010']['原件'],docs['V010']['身份']),(obj,identity))

    def test_permissions_checked_against_all_other_roles(self):
        first=self.add(1)
        second=self.add(2)
        self.add(3)
        self.f.data['附件'].extend([dict(版本号='V002',摘要值=first['摘要值'].upper(),公开归档=False),
                                   dict(版本号='V001',路径=second['原件路径'].upper(),公开归档=None)])
        docs=self.scan()
        self.assertEqual([d['代码'] for d in docs.values()],
                         ['PDF_PERMISSION_CONFLICT','PDF_PERMISSION_CONFLICT','PDF_READY'])

    def test_identity_and_content_conflicts_never_win_by_sort_order(self):
        one=self.add(1)
        self.add(2,本件文号=one['本件文号'])
        three=self.add(3)
        self.add(4,原件路径=three['原件路径'],摘要值=three['摘要值'])
        self.add(5)
        docs=self.scan()
        self.assertEqual([d['代码'] for d in docs.values()],
                         ['PDF_VERSION_CONFLICT']*2+['PDF_IDENTITY_CONFLICT']*2+['PDF_READY'])
        self.f.data['文件版本'].reverse()
        self.assertEqual(self.scan(),docs)

    def test_duplicate_ids_block_only_that_id_and_exact_repeats_choose_lowest_id(self):
        self.add(1)
        self.add(2,版本号='V001')
        original=self.add(4)
        self.f.data['文件版本'].append(dict(original,版本号='V003'))
        docs=self.scan()
        self.assertEqual([d['代码'] for d in docs.values()],['PDF_ID','PDF_READY','PDF_DUPLICATE'])

    def test_same_bytes_with_different_status_cannot_inherit_existing_approval(self):
        pending=self.add(1,状态='待核')
        self.f.data['文件版本'].append(dict(pending,版本号='V002',状态='有效'))
        self.add(3)
        docs=self.scan()
        self.assertEqual([d['代码'] for d in docs.values()],['PDF_IDENTITY_CONFLICT']*2+['PDF_READY'])

    def test_corrupted_wrong_length_or_wrong_type_stays_local(self):
        self.add(1,大小=False)
        self.add(2,大小=400)
        self.add(3,摘要值='a'*64)
        invalid=self.add(4)
        raw=b'<html>wrong</html>'
        (self.root/invalid['原件路径']).write_bytes(raw)
        invalid.update(摘要值=hashlib.sha256(raw).hexdigest(),大小=len(raw))
        good=self.add(5)
        del good['大小']
        docs=self.scan()
        self.assertEqual([d['代码'] for d in docs.values()],['PDF_SIZE','PDF_SIZE','PDF_HASH','PDF_CONTENT','PDF_READY'])
        self.assertEqual(docs['V005']['原件']['大小'],(self.root/good['原件路径']).stat().st_size)

    def test_evidence_digest_pins_the_selected_row_not_the_entire_ledger(self):
        one=self.add(1)
        self.add(2)
        before=self.scan()
        self.assertEqual(before['V001']['依据摘要'],b._fp(one))
        one.update(原件定位='第三页')
        after=self.scan()
        self.assertNotEqual(before['V001']['依据摘要'],after['V001']['依据摘要'])
        self.assertEqual(before['V002'],after['V002'])

    def test_gaps_bind_by_exact_visit_and_exclude_hash_and_path_independently(self):
        first=self.add(1)
        second=self.add(2)
        self.add(3)
        second_raw=(self.root/second['原件路径']).read_bytes()
        self.f.visit((self.root/first['原件路径']).read_bytes())
        self.f.visit(b'new')
        journal=b.read(self.f.journal)
        old=journal['尝试记录'][self.f.key][0]
        old['证据']=second['原件路径'].replace('/','\\').upper()
        old['记录号']=b.digest({k:v for k,v in old.items() if k not in ('登记时间','记录号')})
        self.f.journal.write_text(json.dumps(journal),encoding='utf8')
        gap={k:old[k] for k in ('记录号','编号')}
        self.assertEqual([d['代码'] for d in self.scan([gap]).values()],['PDF_HISTORY']*2+['PDF_READY'])
        self.assertRaises(ValueError,self.scan,[dict(gap,记录号='1'*20)])
        self.assertEqual((self.root/second['原件路径']).read_bytes(),second_raw)

    def test_corrupt_ledger_and_foreign_scope_fail_closed(self):
        self.add(1)
        self.save()
        self.assertRaises(ValueError,b._selection_scan,self.root,dict(地区='其他省'),[])
        self.f.data['范围号']='8'*20
        self.assertRaises(ValueError,self.scan)
        self.f.data['范围号']=self.f.plan['范围号']
        self.f.data['附件'].append(None)
        self.assertRaises(ValueError,self.scan)

    def test_subset_checks_all_permissions_without_reading_outside_documents(self):
        first=self.add(1)
        self.add(2)
        self.add(3)
        self.f.data['附件'].append(dict(版本号='V003',摘要值=first['摘要值'],公开归档=False))
        self.save()
        with patch.dict(b._selection_scan.__globals__) as env:
            reads=[]
            def inspect(folder, data):
                reads.append(data['文件版本'][0]['版本号'])
                return original(folder,data)
            original=env['team_candidates']
            env['team_candidates']=inspect
            docs=b._selection_scan(self.root,self.job,[],only=['V001','V002'])
        self.assertEqual([d['代码'] for d in docs],['PDF_PERMISSION_CONFLICT','PDF_READY'])
        self.assertEqual(reads,['V002'])

    def test_a_changed_ledger_is_not_a_valid_partial_snapshot(self):
        self.add(1)
        original=b.team_candidates
        def change(*args):
            answer=original(*args)
            with (self.root/'results.json').open('a',encoding='utf8') as f:f.write(' ')
            return answer
        with patch.dict(b._selection_scan.__globals__,team_candidates=change):
            self.assertRaisesRegex(ValueError,'核验期间',self.scan)
