"""Recheck real DOM bytes and synthetic browser receipts with no network or workspace writes."""
import argparse
import json
from pathlib import Path
import tempfile
import unittest
import test_automation as fixture

b=fixture.batch


class Columns(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.source=self.root/'src'
        self.path=b._columns_demo(self.source)
        self.manifest=b.read(self.path)
        self.nodes=self.manifest['栏目树']

    def run_cli(self,*args):
        parser=argparse.ArgumentParser()
        b._columns_parser(parser.add_subparsers())
        return b._columns_run(parser.parse_args(['columns',*map(str,args)]))

    def html(self,index,before,after,page=1):
        row=self.nodes[index]['页面'][page-1]
        p=self.source/row['路径']
        body=p.read_text(encoding='utf-8')
        self.assertIn(before,body)
        p.write_text(body.replace(before,after),encoding='utf-8')
        row.update(b.file_facts(self.source,row['路径']))

    def review(self):
        self.path.write_text(json.dumps(self.manifest,ensure_ascii=False),encoding='utf-8')
        return b._columns_review(self.path)

    def test_baseline(self):
        self.assertEqual(self.run_cli('selftest')['栏目自检'],'通过')
        self.run_cli('demo','--out',self.root/'demo')
        demo=self.root/'demo'
        self.run_cli('review',demo/'演练'/'清单.json','--out',self.root/'review')
        for name in ['栏目核验.json','栏目明细.csv','补查队列.csv']:
            self.assertEqual((demo/name).read_bytes(),(self.root/'review'/name).read_bytes())
        result=b.read(demo/'栏目核验.json')
        self.assertEqual(result['含子栏通过数'],6)
        self.assertEqual(result['明细'][0]['子栏目'],['C'+str(n) for n in range(1,8)])
        self.assertFalse(result['全树核对通过'])
        self.assertFalse(result['允许自动结案'])
        with self.assertRaises(ValueError):self.run_cli('review',self.path,'--out',self.source/'child')
        with self.assertRaises(FileExistsError):self.run_cli('review',self.path,'--out',demo)

    def test_no_controls_no_counter_requires_independent_evidence(self):
        self.html(1,'共17条','')
        self.assertEqual(self.review()['明细'][1]['边界候选'],'未证明')
        hrefs=[dict(url=row['网址']) for row in self.nodes[1]['条目']]
        p=self.source/'api.json'
        def save():
            p.write_text(json.dumps(dict(total=17,result=dict(list=hrefs))),encoding='utf-8')
            self.nodes[1]['总量凭证']=dict(b.file_facts(self.source,p.name),网址='https://offline.example.gov.cn/endpoint',
                读取时间='2026-12-31T11:00:00+08:00',总数字段='total',列表字段='result.list',网址字段='url')
        save()
        self.assertEqual(self.review()['明细'][1]['边界候选'],'单页响应互证')
        hrefs.reverse()
        save()
        self.assertEqual(self.review()['明细'][1]['边界候选'],'未证明')

    def test_reused_evidence_locator_and_self_referencing_list(self):
        first,second=self.nodes[1]['条目'][:2]
        second.update({key:first[key] for key in ['摘要值','大小','定位','路径']})
        self.html(2,'C2-item1.html','pages.html')
        result=self.review()['明细']
        self.assertEqual(result[1]['已处置数'],16)
        self.assertFalse(result[2]['本栏核对通过'])

    def test_hidden_total_and_unrelated_counter(self):
        self.html(1,'共17条','<span style="display:none">共17条</span>')
        self.html(1,'</body>','共17条</body>')
        self.assertFalse(self.review()['明细'][1]['本栏核对通过'])

    def test_browser_handoff(self):
        # Use the browser module’s own receipt with a separately captured viewer DOM.
        other=self.root/"browser"
        other.mkdir()
        response=b._browser_demo(other)
        (other/"evidence").rename(self.source/"evidence")
        row=response['附件'][0]
        self.nodes[7]['附件']=[row]
        self.assertFalse(self.review()['全树核对通过'])
        row.update(可读性='可读',完整性='完整',定位='虚构样例第1页')
        self.assertTrue(self.review()['全树核对通过'])
        self.assertFalse(self.review()['末页确认'])
        row.update(来源页='https://offline.example.gov.cn/elsewhere.html')
        self.assertFalse(self.review()['全树核对通过'])

    def test_dynamic_and_redirect(self):
        self.html(1,'共17条','共17条<button>加载更多</button>')
        self.html(2,'<body>','<body><meta http-equiv="refresh">')
        self.html(4,'<body>','<body hidden>')
        rows=self.review()['明细']
        for n in [1,2,4]:self.assertEqual(rows[n]['边界候选'],'未证明')

    def test_duplicate_crosspage_wrong_next_and_bad_clock(self):
        self.html(2,'C2-item2.html','C2-item1.html',2)
        self.html(3,'?page=2','?page=3')
        self.nodes[4]['页面'][0]['读取时间']='2026-12-30T12:00:00+08:00'
        self.nodes[5]['页面'][0]['页码']=3
        rows=self.review()['明细']
        for n in (2,3,4,5):self.assertEqual(rows[n]['边界候选'],'未证明')

    def test_inclusive_window_and_inversion(self):
        self.html(3,'2023-12-31','2024-01-01',2)
        self.assertEqual(self.review()['明细'][3]['边界候选'],'未证明')
        self.html(3,'2024-01-01','2023-12-31',2)
        self.html(3,'2026-02-01','2023-12-30')
        self.assertEqual(self.review()['明细'][3]['边界候选'],'未证明')
        self.html(3,'2023-12-30','2026-02-01 2026-03-01')
        self.assertEqual(self.review()['明细'][3]['边界候选'],'未证明')

    def test_entry_evidence(self):
        self.nodes[1]['条目'].pop()
        self.nodes[2]['条目'][0]['去向']='有据排除'
        self.nodes[3]['条目'][0]['路径']='../other.html'
        self.nodes[4]['条目'][0]['摘要值']='0'*64
        rows=self.review()['明细']
        self.assertEqual(rows[1]['已处置数'],16)
        for n in (1,2,3,4):
            self.assertNotEqual(rows[n]['边界候选'],'未证明')
            self.assertFalse(rows[n]['本栏核对通过'])

    def test_tree_missing_orphan_cycle(self):
        missing=self.nodes.pop(1)
        self.assertIn('补齐实际子栏目快照',[r['下一步'] for r in self.review()['补查队列']])
        self.nodes.append(missing)
        self.html(0,'list.html','new.html')
        self.assertFalse(self.review()['明细'][-1]['含子栏核对通过'])
        self.html(0,'new.html','list.html')
        missing['类型']='聚合'
        self.html(-1,'C1-item1.html','main.html')
        with self.assertRaises(ValueError):self.review()

    def test_strict_file_clock_and_hash(self):
        self.nodes[1]['页面'][0]['摘要值']='f'*64
        self.nodes[2]['页面'][1]['读取时间']=self.nodes[2]['页面'][0]['读取时间']
        self.nodes[3]['页面'][0]['路径']='../outside.html'
        for row in self.review()['明细'][1:4]:self.assertFalse(row['本栏核对通过'])

    def test_mixed_total_and_more(self):
        self.html(1,'共17条','共16条')
        self.html(2,'第2页','第2页<a href="?page=3">下一页</a>',2)
        self.html(3,'共3页','共4页',2)
        for row in self.review()['明细'][1:4]:self.assertFalse(row['本栏核对通过'])


if __name__=='__main__':unittest.main()
