"""Offline regional snapshots, standalone queues, source boundaries and release parity."""
import argparse
import csv
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
import test_automation as auto

b=auto.batch
ROOT=Path(__file__).resolve().parents[1]


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.dest=self.root/'output'

    def run_catalog(self,*args):
        cli=argparse.ArgumentParser()
        b._catalog_parser(cli.add_subparsers(dest='cmd'))
        return b._catalog_run(cli.parse_args(['catalog',*map(str,args)]))

    def test_all_historical_routes_and_counts(self):
        for y,n,direct in [(2023,3208,118),(2024,3210,118),(2025,3209,117),(2026,3211,118)]:
            result=b._catalog_summary(y)
            self.assertEqual((result['内地节点'],result['省直连县级含直辖市']),(n,direct))
            self.assertEqual(len(result['无县级子节点']),4)
        self.assertEqual(self.run_catalog('verify')['历史路径校验'],'通过')

    def test_lookup_disambiguation_and_real_parents(self):
        self.assertTrue(self.run_catalog('lookup','--year',2024,'--name','江北区')['需按上级区分'])
        self.assertEqual(self.run_catalog('lookup','--name','江北区')['匹配'][0]['地区'],'浙江省/宁波市/江北区')
        for code,tail in [('330604','浙江省/绍兴市/上虞区'),('659013','新疆维吾尔自治区/草湖市'),
                          ('429004','湖北省/仙桃市'),('500157','重庆市/两江新区'),('653132','新疆维吾尔自治区/喀什地区/岑岭县')]:
            self.assertEqual(self.run_catalog('lookup','--code',code)['匹配'][0]['归档相对目录'],'国家/'+tail)
        with self.assertRaises(ValueError):self.run_catalog('lookup','--year',2025,'--code','659013')
        for bad in ('浙江省/杭州市/上虞区','浙江省/绍兴市','湖北省/武汉市/仙桃市'):
            with self.assertRaises(ValueError):b._team_route(dict(发文层级='县级',发文地区=bad))

    def test_diff_preserves_history(self):
        r=self.run_catalog('diff','--from-year',2024,'--year',2025,'--out',self.dest)
        self.assertEqual(r['类型'],{'退出':2,'新增':1})
        self.assertFalse(r['已更改底册'])
        with self.assertRaises(FileExistsError):self.run_catalog('diff','--from-year',2025,'--out',self.dest)

    def test_guard_untrusted_candidates(self):
        base='code,name,parent,level\n330000,浙江省,000000,1\n330600,绍兴市,330000,2\n'
        for row in ('330600,绍兴,330000,2','330604,上虞区,330000,3','330604,上虞区,340000,3',
                    '330604,=abc,330600,3','330604,上虞区,330600,0','330604,上虞区,330604,3'):
            with self.assertRaises(ValueError):b._catalog_paths(b._catalog_parse(base+row+'\n'))
        subset=self.root/'bad.csv'
        subset.write_text(base,encoding='utf-8')
        with self.assertRaises(ValueError):self.run_catalog('diff','--from-year',2025,'--candidate',subset,'--out',self.dest)
        self.assertFalse(self.dest.exists())

    def test_zhejiang_export_has_all_paths_unapproved(self):
        r=self.run_catalog('export','--code','330000','--out',self.dest)
        self.assertEqual(r['浙江专题核查项'],102*11)
        self.assertFalse(r['允许自动发布'])
        with (self.dest/'检索导航.csv').open(encoding='utf-8-sig') as f:items=list(csv.DictReader(f))
        self.assertEqual(len(set(i['地区'] for i in items if i['来源类别']=='门户')),102)
        self.assertTrue(all(i['状态']=='候选' and not i['复核日期'] for i in items))
        self.assertGreaterEqual(len(items),102)
        self.assertTrue(any(i['来源类别']=='公报' and i['地区']=='浙江省/绍兴市' for i in items))

    def test_embedded_nav_and_team_stop(self):
        state=dict(导航={},索引头={},线索=[],现状={},异常明细={},导航头='')
        area='浙江省/绍兴市/上虞区'
        def navigate():return b._guide_plan(state,area,['X2'])['路线'][0]
        r=navigate()
        self.assertTrue(r['本级入口'] and r['需实测入口'])
        key,item=next((k,x) for k,x in b._catalog_nav().items() if k[0]==area and x['来源类别']=='门户')
        state['导航'][key]={**item,'状态':'停用'}
        self.assertNotIn(key[2],[x['入口'] for x in navigate()['本级入口']])

    def test_current_roots_do_not_leak_into_older_plan(self):
        r=self.run_catalog('plan','--code','500000','--start','2024-01-01','--as-of','2024-12-31','--out',self.dest)
        self.assertIn('2024',r['全国口径']['区划版本'])
        rows=b.read(self.dest/'500000-01'/'plan.json')['地区与检索组']
        self.assertIn('重庆市/江北区',{x['地区'] for x in rows})
        self.assertNotIn('重庆市/两江新区',{x['地区'] for x in rows})

    def test_offline_route(self):
        r=self.run_catalog('routes','--code','330600','--group','Q-E06')
        self.assertFalse(r['允许据此结案'])
        self.assertTrue(r['路线'][0]['需实测入口'])
        self.assertEqual(r['地区'],'浙江省/绍兴市')

    def test_plan_52_groups_all_pending(self):
        r=self.run_catalog('plan','--code','330000','--preset','full','--start','2024-01-01',
                           '--as-of','2026-12-31','--out',self.dest)
        self.assertEqual((r['本次地区'],r['计划组合'],r['已发布']),(102,5304,0))
        rows=b.read(self.dest/'330000-01'/'results.json')['检索日志']
        self.assertEqual(len(rows),5304)
        self.assertTrue(all(x['状态']=='未查' and not x['末页确认'] for x in rows))

    def test_shard_and_overlap(self):
        ans=self.run_catalog('plan','--code','510000','--preset','full','--start','2023-01-01',
                             '--as-of','2026-12-31','--out',self.dest)
        self.assertGreater(ans['批次'],1)
        allkeys=[]
        for f in self.dest.glob('*/plan.json'):
            rows=b.read(f)['地区与检索组']
            self.assertLessEqual(len(rows),10000)
            allkeys.extend((x['地区'],x['检索组']) for x in rows)
        self.assertEqual(len(set(allkeys)),ans['计划组合'])
        self.assertEqual(ans['已发布'],0)

    def test_same_region_already_on_board_deferred(self):
        c=auto.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        rows=b.board_read(c.sheet)
        rows.append(b._board_event(类型='草稿',任务号='DEMO2',状态='待发布',优先级='P1',
                                   地区='浙江省/绍兴市/上虞区',任务内容='复查公告'))
        f=self.root/'snapshot.csv'
        b.board_write(f,rows)
        before=f.read_bytes()
        result=self.run_catalog('plan','--code','330600','--each','--start','2025-01-01','--as-of','2026-12-31',
                                '--out',self.dest,'--sheet',f,'--table-id',c.table)
        self.assertEqual((result['本次地区'],result['同地区暂缓数'],result['批次']),(6,1,6))
        self.assertEqual(f.read_bytes(),before)

    def test_audit_empty_unknown_duplicate_and_cost(self):

        def run(rows,out):
            f=self.root/(out.name+'.csv')
            b._catalog_csv(f,b._SAMPLE_HEADER,rows)
            return self.run_catalog('audit','--out',out,'--sample',f)['样本合计']
        self.assertIsNone(run([],self.dest)['召回率'])
        rows=[['330604','公报',str(i),p,q,'外部核查记录',2] for i,(p,q) in enumerate([('是','是'),('是','否'),('否','是')])]
        total=run(rows,self.root/'valid')
        self.assertEqual((total['漏检'],total['误收'],total['复查分钟'],total['召回率']),(1,1,6,0.5))
        with self.assertRaises(ValueError):run(rows+rows,self.root/'bad')

    def test_static_bundle_has_working_offline_commands(self):
        docs=runpy.run_path(str(ROOT/'tools/release.py'))['packaged_sources']()
        for name,raw in docs.items():
            file=self.root/name
            file.parent.mkdir(parents=True,exist_ok=True)
            file.write_bytes(raw)
        for mode,flag in [('opportunity','--selftest'),('catalog','verify'),('pagecheck','--selftest'),('checkup','--offline')]:
            r=subprocess.run([sys.executable,'-IB',str(self.root/'scripts/batch.py'),mode,flag],
                             capture_output=True,encoding='utf-8',timeout=30)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertTrue(json.loads(r.stdout))
