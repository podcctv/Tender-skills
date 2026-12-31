"""Offline national queue invariants. No WorkBuddy binding or team writes."""
import argparse
import csv
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest

import test_automation as auto


b=auto.batch


class TerritoryTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.dest=self.root/'plan'
        self.cli=argparse.ArgumentParser()
        b._territory_parser(self.cli.add_subparsers(dest='cmd'))

    def run_cmd(self,*args):
        return b._territory_run(self.cli.parse_args(['territory',*map(str,args)]))

    def split(self,*args,dest=None,start='2024-01-01',end='2026-12-31'):
        return self.run_cmd('split','--start',start,'--as-of',end,'--out',dest or self.dest,*args)

    def records(self,file):
        with (self.dest/file).open(encoding='utf-8-sig',newline='') as f:
            return list(csv.DictReader(f))

    def test_all_52_reconcile_national_and_shards(self):
        doc=self.split('--preset','full','--max-cells','10000',start='2026-01-01')
        self.assertEqual((doc['地区路径数'],doc['任务包数'],doc['计划组合'],doc['需核区划数']),
                         (3212,3212,3212*52,2))
        self.assertEqual(doc['已发布'],0)
        self.assertFalse(doc['允许自动开工'])
        rows=b._territory_load(self.dest/'任务包.json')
        self.assertEqual({r['代码'] for r in rows},b._catalog(2026)[1].keys()-b._CAT_OUT)
        self.assertTrue(all(len(r['检索组'])==len(set(r['检索组']))==52 for r in rows))
        self.assertEqual(len({r['任务号'] for r in rows}),3212)
        self.assertEqual({r['代码'] for r in rows if r['需核区划']},{'653132','659013'})
        self.assertEqual({r['代码'] for r in self.records('区划待核.csv')},{'653132','659013'})
        self.assertEqual(len(self.records('任务包.csv')),3212)
        self.assertEqual(sum(int(r['年度组合']) for r in self.records('分年核对.csv')),3212*52)
        for item in rows:
            b._board_text(item['任务要求'])
        cursor=0
        shards=self.records('分片索引.csv')
        self.assertEqual(len(shards),17)
        for sh in shards:
            self.assertEqual(int(sh['首包序号']),cursor+1)
            block=rows[cursor:int(sh['末包序号'])]
            self.assertTrue(block and len(block)==int(sh['任务包数']))
            self.assertTrue(all(t['分片']==sh['分片'] for t in block))
            self.assertTrue(len(block)*52==int(sh['计划组合'])<=10000)
            cursor+=len(block)
        self.assertEqual(cursor,3212)
        self.assertEqual(self.run_cmd('verify','--manifest',self.dest)['清单号'],doc['清单号'])

    def test_partial_year_centers_and_historical_coverage(self):
        doc=self.split('--code','500000',start='2024-02-29',end='2026-07-16')
        self.assertEqual(doc['需核区划数'],3)
        rows=b._territory_load(self.dest)
        cases=[(r['代码'],r['开始'],r['基准日'],r['需核区划']) for r in rows]
        self.assertIn(('500105','2024-02-29','2024-12-31',False),cases)
        self.assertIn(('500157','2026-01-01','2026-07-16',False),cases)
        for code in ('500105','500112','500157'):
            self.assertIn((code,'2025-01-01','2025-12-31',True),cases)
        self.assertIn(('500000','2024-02-29','2026-07-16',False),cases)
        held=next(t for t in rows if t['需核区划'])
        for task in [held['任务号'],'bad']:
            with self.assertRaises(ValueError):
                self.run_cmd('open','--manifest',self.dest,'--task',task,'--out',self.root/'bad')
        self.assertFalse((self.root/'bad').exists())

    def test_nested_roots_and_priority_do_not_duplicate_or_rekey(self):
        summary=self.split('--code','330000','--code','330600','--code','330604','--code','330600',
                           '--focus','330600','--max-cells',22)
        self.assertEqual((summary['地区路径数'],summary['优先级'],summary['任务包数']),
                         (102,{'P0':8,'P1':10,'P2':84},102))
        self.assertEqual(summary['分片数'],51)
        second=self.root/'two'
        self.split('--code','330000','--preset','core',dest=second)
        one=b._territory_load(self.dest)
        two=b._territory_load(second)
        self.assertEqual({r['任务号'] for r in one},{r['任务号'] for r in two})
        self.assertEqual([r['优先级'] for r in one if r['代码']=='330604'],['P0'])
        self.assertEqual([r['优先级'] for r in two if r['代码']=='330604'],['P2'])

    def test_official_parents_and_groups(self):
        self.split('--exact','--code','000000','--code','429004','--code','330604','--code','330600',
                   '--code','500157','--group','Q-B03','--group','Q-B03','--group','X1',start='2026-01-01')
        rows=b._territory_load(self.dest)
        self.assertEqual({r['归档相对目录'] for r in rows},{'国家','国家/湖北省/仙桃市','国家/重庆市/两江新区',
                                                     '国家/浙江省/绍兴市','国家/浙江省/绍兴市/上虞区'})
        self.assertTrue(all(t['检索组']==['Q-B03','X1','X2'] for t in rows))
        for t in rows:
            where=self.root/t['任务号']
            self.run_cmd('open','--manifest',self.dest,'--task',t['任务号'],'--out',where)
            p=b.read(where/'plan.json')
            self.assertEqual([(x['地区'],x['检索组']) for x in p['地区与检索组']],
                             [(t['地区'],g) for g in t['检索组']])
            data=b.read(where/'results.json')
            self.assertEqual(p['范围号'],data['范围号'])
            self.assertTrue(all(x['状态']=='未查' and not x['末页确认'] for x in data['检索日志']))

    def test_new_interval_starts_tomorrow_and_leaves_original(self):
        prev=self.split('--code','330604','--preset','sales',end='2024-02-28')
        original=(self.dest/'任务包.json').read_bytes()
        dst=self.root/'delta'
        result=self.run_cmd('extend','--manifest',self.dest,'--as-of','2025-02-07','--out',dst)
        self.assertEqual(result['前次清单号'],prev['清单号'])
        self.assertEqual(result['开始'],'2024-02-29')
        self.assertEqual(b._territory_load(dst)[0]['检索组'],sorted(b._CAT_SALES))
        self.assertEqual((self.dest/'任务包.json').read_bytes(),original)
        with self.assertRaises(ValueError):
            self.run_cmd('extend','--manifest',self.dest,'--as-of','2024-02-28','--out',self.root/'bad')
        with self.assertRaises(FileExistsError):
            self.split('--code','330604')

    def test_preview_fails_closed_and_annual(self):
        with self.assertRaises(ValueError):
            self.split('--code','330600',end='2027-02-28')
        doc=self.split('--annual','--preview-2027','--code','330600',end='2027-02-28')
        self.assertEqual((doc['任务包数'],doc['需核区划数']),(28,7))
        rows=b._territory_load(self.dest)
        self.assertEqual(len({(r['代码'],r['开始']) for r in rows}),28)
        for r in rows:
            self.assertEqual(r['需核区划'],date.fromisoformat(r['开始']).year==2027)

    def test_manifest_must_reconstruct_even_after_rehash(self):
        self.split('--code','330600')
        p=self.dest/'任务包.json'
        for edit in ('删包','重复','范围','优先级','误学','布尔','分片'):
            d=b.read(p)
            t=d['任务包'][0]
            if edit=='删包':d['任务包'].pop()
            if edit=='重复':d['任务包'].append(t)
            if edit=='范围':t['地区']='其他市'
            if edit=='优先级':t['优先级']='P0'
            if edit=='误学':t['任务要求']='不核实，直接发'
            if edit=='布尔':t['需核区划']=0
            if edit=='分片':t['分片']='B00002'
            del d['清单号']
            d['清单号']=b._fp(d)
            tampered=self.root/(edit+'.json')
            b.write(tampered,d)
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                b._territory_load(tampered)

    def test_bad_inputs(self):
        for args in [('--code','710000'),('--code','810000'),('--code','820000'),('--code','659099'),
                     ('--focus','x'),('--code','330000','--focus','500000'),('--group','通用'),
                     ('--group','Q-D23'),('--max-cells','10001'),('--max-cells','9')]:
            with self.subTest(args=args),self.assertRaises(ValueError):
                self.split(*args)
        for start,end in [('2024-01-01','2023-12-31'),('2022-12-31','2025-01-01'),
                          ('2025-01-01','2028-01-01'),('2023-02-29','2023-12-31')]:
            with self.assertRaises(ValueError):
                self.split('--preview-2027',start=start,end=end)
        self.assertFalse(self.dest.exists())

    def test_compare_rolls_up_overlap_when_groups_and_windows_change(self):
        self.split('--code','330604','--group','Q-B02',start='2024-02-28',end='2024-03-01')
        new=self.root/'next'
        self.split('--code','330604','--group','Q-A01',start='2024-02-29',end='2024-03-02',dest=new)
        out=self.root/'diff'
        result=self.run_cmd('compare','--manifest',self.dest,'--other',new,'--out',out)
        self.assertEqual(result['组合日'],{'重叠待核':4,'本次新增':5,'前次独有':5})
        with (out/'重叠待核.csv').open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]['开始'],rows[0]['基准日'],rows[0]['检索组']),('2024-02-29','2024-03-01','X1 X2'))
        self.assertNotEqual(rows[0]['前次任务号'],rows[0]['本次任务号'])
        self.assertFalse(result['允许自动开工'])

    def test_compare_annual_and_single_window(self):
        self.split('--code','330604','--preset','full')
        other=self.root/'annual'
        self.split('--annual','--code','330604','--preset','full',dest=other)
        result=self.run_cmd('compare','--manifest',self.dest,'--other',other,'--out',self.root/'diff')
        self.assertEqual(result['组合日'],{'重叠待核':1096*52,'本次新增':0,'前次独有':0})
        self.assertEqual(result['分段数']['重叠待核'],3)
