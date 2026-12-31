"""Public CLI tests for procurement identifiers, event linkage and contract follow-up."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[1]/'src'/'low-altitude-policy'/'scripts'/'batch.py'


def invoke(*args):
    r=subprocess.run([sys.executable,'-IB','-X','utf8',SCRIPT,'opportunity',*args],
                     capture_output=True,encoding='utf-8',timeout=30)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


class LinkageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=tempfile.TemporaryDirectory()
        cls.addClassCleanup(d.cleanup)
        cls.demo=Path(d.name)/'demo'
        cls.original=invoke('linkage-demo','--out',cls.demo)

    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)/'fixture'
        shutil.copytree(self.demo/'示例批次',self.root)
        self.source=self.root/'results.json'
        self.obj=json.loads(self.source.read_bytes())
        self.ev={x['事件号']:x for x in self.obj['项目事件']}
        self.doc={x['版本号']:x for x in self.obj['文件版本']}
        self.cl={x['条款号']:x for x in self.obj['条款']}
        self.i=0

    def scan(self,day='2030-02-02'):
        self.i+=1
        self.output=self.root/str(self.i)
        self.source.write_text(json.dumps(self.obj,ensure_ascii=False),encoding='utf8')
        before=self.source.read_bytes()
        self.stats=invoke('scan',self.root,'--as-of',day,'--out',self.output)
        self.assertEqual(before,self.source.read_bytes())
        report=json.loads((self.output/'商机研判.json').read_bytes())
        return {c['事件号']:c for c in report['线索']}

    def rows(self,key):
        with (self.output/(key+'.csv')).open(encoding='utf-8-sig',newline='') as f:
            return list(csv.DictReader(f))

    def test_linked_project_and_distinct_package(self):
        c=self.scan()
        self.assertEqual(self.stats['队列计数'],{'投标评估':1,'续采复查':1,'补查':2})
        self.assertEqual(self.stats['项目链数'],4)
        self.assertEqual(self.stats['存量数'],1)
        self.assertEqual(self.stats['关联缺口数'],2)
        self.assertEqual([x['事件号'] for x in c['L4']['证据链']],['L1','L2','L3','L4'])
        self.assertEqual(c['L4']['存量']['距约定截止天数'],36)
        self.assertEqual(c['L5']['处理队列'],'投标评估')
        self.assertEqual(c['L6']['处理队列'],'补查')
        self.assertEqual(c['L7']['处理队列'],'补查')
        self.assertEqual(len(self.rows('项目链')),7)
        self.assertEqual(len(self.rows('关联缺口')),2)
        self.assertEqual(self.rows('存量跟踪')[0]['供应商'],'虚构甲公司')
        for name in ['项目链','关联缺口','存量跟踪']:
            self.assertEqual((self.output/(name+'.csv')).read_bytes(),(self.demo/(name+'.csv')).read_bytes())
            self.assertTrue(all(x['虚构示例']=='是' for x in self.rows(name)))

    def test_stable_order_and_cutoff(self):
        old=self.scan()
        self.obj['项目事件'].reverse()
        self.assertEqual(old,self.scan())
        c=self.scan('2030-01-20')
        self.assertNotIn('L3',c)
        self.assertNotIn('L4',c)
        self.assertFalse(self.rows('存量跟踪'))

    def test_wrong_id_substring_and_unchecked_link(self):
        self.cl['CL2']['原文短摘']='包含 YX-010 的编号'
        c=self.scan()
        self.assertEqual(c['L1']['处理队列'],'补查')
        self.assertEqual(c['L4']['处理队列'],'补查')
        self.cl['CL2']['原文短摘']='明确引用 YX-01。'
        self.ev['L2']['关联已核']=False
        self.assertEqual(self.scan()['L1']['处理队列'],'补查')
        self.ev['L2'].update(关联已核=True,关联条款号='CL1')
        self.assertEqual(self.scan()['L1']['处理队列'],'补查')

    def test_cross_domain_short_identifier_does_not_merge(self):
        self.ev['L7'].pop('上游采购编号')
        self.ev['L7'].update(项目号='T-06',采购编号='CG-06')
        c=self.scan()
        self.assertIn('L6',c)
        self.assertIn('L7',c)
        self.assertNotEqual(c['L6']['线索号'],c['L7']['线索号'])
        self.assertEqual(c['L6']['处理队列'],'补查')
        self.ev['L7']['采购人']='独立单位'
        c=self.scan()
        self.assertEqual(c['L6']['处理队列'],'投标评估')
        self.assertEqual(c['L7']['处理队列'],'存量跟踪')

    def test_explicit_correction_can_retire_old_notice(self):
        self.ev['L7'].update(阶段='更正',更正后阶段='撤销',更正对象='L6',关联条款号='CL7',关联已核=True)
        self.cl['CL7']['原文短摘']='撤销 CG-06。'
        c=self.scan()
        self.assertNotIn('L6',c)
        self.assertEqual(c['L7']['处理队列'],'已关闭')
        self.ev['L7'].pop('关联条款号')
        c=self.scan()
        self.assertEqual(c['L6']['处理队列'],'补查')
        self.assertEqual(c['L7']['处理队列'],'补查')

    def test_corrupt_evidence_blocks_cross_domain_links(self):
        (self.root/'evidence/L3.txt').write_bytes(b'changed')
        c=self.scan()
        self.assertEqual(c['L3']['处理队列'],'补查')
        self.assertEqual(c['L4']['处理队列'],'补查')
        self.assertEqual(self.rows('存量跟踪'),[])

    def test_changed_supplier_or_dates_hold_stock(self):
        self.ev['L4']['供应商']='另一单位'
        self.assertEqual(self.scan()['L4']['处理队列'],'补查')
        self.ev['L4'].update(供应商='虚构甲公司',合同截止='2029-12-31')
        self.assertEqual(self.scan()['L4']['处理队列'],'补查')
        self.assertEqual(self.rows('存量跟踪'),[])

    def test_renewal_or_extension_is_not_a_new_bid(self):
        self.ev['L4']['续签结果']='已延期'
        c=self.scan()
        self.assertEqual(c['L4']['处理队列'],'存量跟踪')
        self.assertNotIn('距约定截止天数',c['L4']['存量'])
        self.ev['L4'].update(续签结果='未见后续',续签已排查=False)
        self.assertEqual(self.scan()['L4']['处理队列'],'补查')

    def test_separate_known_procurement_ids_same_project(self):
        self.ev['L7'].pop('上游采购编号')
        self.ev['L7'].update(项目号='T-06',采购编号='CG-07')
        self.doc['VL7']['原文链接']='https://demo.example.invalid/L7'
        c=self.scan()
        self.assertNotEqual(c['L6']['线索号'],c['L7']['线索号'])
        self.assertEqual(c['L6']['处理队列'],'投标评估')
        self.assertEqual(c['L7']['处理队列'],'存量跟踪')

    def test_no_wide_award_leak_to_new_round(self):
        self.ev['L7'].pop('上游采购编号')
        self.ev['L7'].update(项目号='T-06',采购编号='CG-06',标包='项目整体')
        self.doc['VL7']['原文链接']='https://demo.example.invalid/L7'
        self.assertEqual(self.scan()['L6']['处理队列'],'补查')
        self.ev['L6'].update(轮次='2')
        self.assertEqual(self.scan()['L6']['处理队列'],'投标评估')

    def test_escaped_supplier_and_event_sources(self):
        self.ev['L4'].pop('供应商')
        self.ev['L3']['供应商']=' =1+1'
        self.scan()
        row=self.rows('存量跟踪')[0]
        self.assertEqual(row['供应商'],"'=1+1")
        self.assertEqual(row['供应商事件'],'L3')
        self.assertEqual(row['合同开始事件'],'L4')


if __name__=='__main__':
    unittest.main()
