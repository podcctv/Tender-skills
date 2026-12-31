"""Synthetic market integration. Never use the WorkBuddy workspace or network."""
import copy
import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from test_automation import batch as b


class Market(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.demo = cls.root / 'demo'
        cls.day = date(2026, 12, 31)
        cls.args = dict(market_cmd='demo', as_of='2026-12-31', since='2026-12-20', out=cls.demo, year=None)
        cls.summary = b._market_run(SimpleNamespace(**cls.args))
        cls.dirs = sorted((cls.demo / '演练批次').iterdir())
        cls.index = cls.demo / '穿透索引.json'
        cls.args.update(market_cmd='scan', batches=cls.dirs, index=cls.index)
        cls.report = b.read(cls.demo / '商机全景.json')

    def run_scan(self, **kwargs):
        return b._market_run(SimpleNamespace(**{**self.args, **kwargs}))

    def test_territory_and_actors(self):
        s = self.summary
        self.assertEqual([s[k] for k in ['批次数', '线索数', '项目数', '合并同件', '时间排除数', '待定位']],
                         [3, 22, 17, 1, 1, 1])
        self.assertEqual(s['优先级分布'], {'P0': 3, 'P1': 6, 'P2': 3, '观察': 3, '待核': 3, '存量': 2, '关闭': 2})
        items = [r for r in self.report['商机'] if r['区划代码'] == '330604']
        self.assertEqual(len({r['项目键'] for r in items}), 1)
        self.assertEqual([len(r['证据']) for r in items], [8, 8])
        self.assertEqual([(r['标包'], r['优先级'], r['金额元']) for r in items],
                         [('包一', 'P0', '1300000.00'), ('包二', 'P1', '1100000.00')])
        self.assertEqual(len(self.report['归并'][0]['来源节点']), 2)
        self.assertFalse(any(r['项目号'] == 'SIM-22' for r in self.report['商机']))

    def test_independent_replay_and_order(self):
        def snapshot():
            return {p: p.read_bytes() for d in self.dirs for p in d.rglob('*') if p.is_file()}
        before = snapshot()
        out = self.root / 'replay'
        s = self.run_scan(batches=list(reversed(self.dirs)) + [self.dirs[0]], out=out)
        self.assertEqual(s['变化条数'], 19)
        self.assertEqual(before, snapshot())
        for p in self.demo.iterdir():
            if p.is_file():
                self.assertEqual((out / p.name).read_bytes(), p.read_bytes(), p.name)
        self.assertTrue(any(c['原状态'] == '招标窗口待核' and c['现状态'] == '结果待查' for c in self.report['变化']))

    def test_empty_and_no_links(self):
        base, ctx = b._trace_prepare(self.dirs)
        empty = b._market_scan(base, ctx, base, date(2025, 12, 31), 2025)
        self.assertEqual(empty['商机'], [])
        self.assertTrue(all(x['辖区项目'] == 0 for x in empty['区域']))
        weak = b._market_scan(base, ctx, base, self.day, 2026)
        self.assertEqual(weak['汇总']['优先级分布']['P0'], 0)

    def test_missing_bytes_and_cross_buyer(self):
        base, ctx = b._trace_prepare(self.dirs)
        idx = b.read(self.index)
        idx = copy.deepcopy(idx)
        item = next(n for n in idx['节点'] if n['项目号'] == 'SIM-2' and n['类型'] == '招标')
        item['采购人'] = '另一主体'
        r = b._market_scan(base, ctx, idx, self.day, 2026)
        row = next(x for x in r['商机'] if x['末节点'] == item['节点号'])
        self.assertEqual((row['优先级'], row['金额元']), ('待核', ''))
        idx = b.read(self.index)
        with tempfile.TemporaryDirectory() as temp:
            for n in idx['节点']:
                if n['项目号'] == 'SIM-2':
                    k = n['节点号']
                    ctx[k] = (ctx[k][0], Path(temp), *ctx[k][2:])
            r = b._market_scan(base, ctx, idx, self.day, 2026)
            self.assertFalse(any(x['优先级'] == 'P0' and x['项目号'] == 'SIM-2' for x in r['商机']))

    def test_exports_and_query_anchors(self):
        for name, count in [('区域全景', 3216), ('区域补查导航', 3212), ('优先跟进', 12),
                            ('待核清单', 3), ('存量跟踪', 2), ('证据索引', 37), ('逐项补查', 22)]:
            with (self.demo / (name + '.csv')).open(encoding='utf-8-sig') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), count)
            self.assertTrue(all(r['虚构示例'] == '是' for r in rows))
            if name == '区域补查导航':
                self.assertEqual(sum(bool(x['门户候选待核']) for x in rows), 103)
                self.assertIn('上虞区', next(x['采购检索'] for x in rows if x['代码'] == '330604'))

    def test_guard_output_dates_and_index(self):
        folder = self.root / 'forbidden'
        for opt in [dict(out=self.demo), dict(out=self.dirs[0] / 'write'), dict(year=2026, as_of='2025-12-31', since=None),
                    dict(since='2026-12-31'), dict(since='wrong'), dict(as_of='2026-02-30')]:
            with self.subTest(opt=opt), self.assertRaises(ValueError):
                self.run_scan(**{**dict(out=folder), **opt})
        idx = b.read(self.index)
        idx['源快照'].clear()
        b.write(self.root / 'bad', idx)
        with self.assertRaises(ValueError):
            self.run_scan(out=folder, index=self.root / 'bad')
        self.assertFalse(folder.exists())

    def test_orphans_not_credited(self):
        d = self.root / 'orphans'
        d.mkdir()
        b.write(d / 'results.json', dict(虚构示例=True, 文件版本=[], 任务指标=[dict(指标号='T1', 条款号='missing')],
                                      售前研判=[dict(研判号='=1+2', 条款号='C1', 适配建议='优先跟进机巢')]))
        out = self.root / 'orphan-report'
        s = self.run_scan(batches=[d], index=None, out=out)
        self.assertEqual((s['辅助记录未匹配'], s['线索数']), (2, 0))
        self.assertIn("'=1+2", (out / '辅助记录复核.csv').read_text(encoding='utf-8-sig'))
        plain = self.root / 'plain'
        plain.mkdir()
        b.write(plain / 'results.json', dict(范围号='ordinary', 文件版本=[]))
        with self.assertRaises(ValueError):
            self.run_scan(batches=[plain, *self.dirs], index=None, out=self.root / 'changed', since=None)

    def test_source_changed_mid_run(self):
        orig = b._trace_prepare
        calls = []
        def prepare(dirs):
            obj, ctx = orig(dirs)
            if calls:
                obj['源快照'] = {}
            calls.append(1)
            return obj, ctx
        out = self.root / 'stale'
        with patch.dict(b._market_run.__globals__, {'_trace_prepare': prepare}), self.assertRaises(ValueError):
            self.run_scan(out=out, since=None)
        self.assertFalse(out.exists())

    def test_existing_trace_example(self):
        source = self.root / 'original-trace'
        r = b._market_scan(*b._trace_demo(source), date(2030, 5, 1), 2026)
        self.assertEqual(r['汇总']['项目数'], 2)
        self.assertEqual(len(r['商机']), 3)
        self.assertTrue(any(i['优先级'] == '存量' and i['阶段'] == '合同' for i in r['商机']))
        self.assertFalse(any(i['优先级'] == 'P0' for i in r['商机']))
