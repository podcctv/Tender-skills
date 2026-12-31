"""Regression cases for as-of market ranking. All source files are local fixtures."""
import copy
from datetime import date
from pathlib import Path
import tempfile
import unittest

from test_automation import batch as b


class MarketRiskTests(unittest.TestCase):
    def fixture(self, factory, predicate):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        base, ctx, idx = factory(root / 'source')
        self.day = date(2030, 5, 1) if factory is b._trace_demo else date(2026, 12, 31)
        self.original = next(n for n in idx['节点'] if n['类型'] == '招标' and predicate(n))
        before = b._market_scan(base, ctx, idx, self.day, 2026)
        self.prior = next(r for r in before['商机'] if r['末节点'] == self.original['节点号'])
        _, self.source, self.version, self.clause, _, self.event = ctx[self.original['节点号']]
        self.review = {n['节点号']: n for n in idx['节点']}
        self.links = idx['关联']
        self.extra = root / 'extra'
        (self.extra / 'evidence').mkdir(parents=True)
        self.batches = sorted((root / 'source').iterdir()) + [self.extra]
        self.data = dict(虚构示例=True, 范围号='DEMO-RISK', 文件版本=[], 条款=[], 项目事件=[])

    def append(self, tag, when, title, text, **updates):
        excerpt = self.event['业务编号'] + ' ' + text
        rel = 'evidence/' + tag + '.txt'
        (self.extra / rel).write_text('虚构演练\n' + title + '\n' + excerpt, encoding='utf-8')
        facts = b.file_facts(self.extra, rel)
        self.data['文件版本'].append(dict(self.version, 版本号=tag, 文件号=tag, 标题=title, 公布=when,
                                    施行=when, 原件路径=rel, 大小=facts['大小'], 摘要值=facts['摘要值']))
        self.data['条款'].append(dict(self.clause, 版本号=tag, 条款号=tag, 原文短摘=excerpt))
        self.data['项目事件'].append(dict(self.event, 事件号=tag, 条款号=tag, 日期=when, 核验日=when, **updates))

    def scan(self, transitions=()):
        b.write(self.extra / 'results.json', self.data)
        base, ctx = b._trace_prepare(self.batches)
        idx = copy.deepcopy(base)
        idx['节点'] = [self.review.get(n['节点号'], n) for n in idx['节点']]
        idx['关联'] = copy.deepcopy(self.links)
        src = self.original
        for tag, relation in transitions:
            dst = next(n for n in idx['节点'] if n['版本号'] == tag)
            link = b._trace_new_edge(src['节点号'], dst['节点号'], relation, '演练')
            link.update(复核人='演练员', 核验日=dst['日期'], 关联已核=True, 定位=dst['定位'],
                        原文短摘=dst['原文短摘'], 跨号依据=dst['原文短摘'])
            idx['关联'].append(link)
            src = dst
        trace = b._trace_scan(base, ctx, idx, self.day)
        self.assertTrue(all(e['已核'] for e in trace['关联']), '原始链应通过穿透校验')
        result = b._market_scan(base, ctx, idx, self.day, 2026)
        return [r for r in result['商机'] if r['项目号'] == self.event['项目号']
                and r['采购人'] == self.event['采购人'] and r['标包'] == self.event['标包']]

    def test_unclassified_later_pause_blocks_urgent_flag(self):
        self.fixture(b._market_demo, lambda n: n['项目号'] == 'SIM-2')
        self.assertEqual(self.prior['优先级'], 'P0')
        self.append('NOTICE', '2026-12-29', '【虚构】有关事项的通知', '本项目暂停采购，另行通知。',
                    阶段='补充通知', 金额='', 金额性质='', 采购方式='', 截止日='')
        rows = self.scan()
        self.assertTrue(rows)
        self.assertTrue(all(r['优先级'] == '待核' for r in rows))

    def test_new_copy_cannot_refresh_older_relation(self):
        self.fixture(b._trace_demo, lambda n: n['标包'] == '包二')
        self.assertEqual(self.prior['优先级'], 'P1')
        rel = self.version['原件路径']
        (self.extra / rel).write_bytes((self.source / rel).read_bytes())
        self.data['文件版本'].append(self.version)
        self.data['条款'].append(self.clause)
        self.data['项目事件'].append(dict(self.event, 核验日=self.day.isoformat(), 复核人='演练员',
                                     原文已核=True, 主体已核=True, 范围已核=True, 条款仍适用=True))
        rows = self.scan()
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0]['优先级'], 'P0')

    def test_retender_has_no_inherited_budget(self):
        self.fixture(b._market_demo, lambda n: n['项目号'] == 'SIM-2')
        self.assertTrue(self.prior['预算有据'])
        self.append('STOP', '2026-12-29', '【虚构】终止公告', '本轮终止。',
                    动作='终止', 金额='', 金额性质='', 采购方式='', 截止日='')
        self.append('NEW', '2026-12-30', '【虚构】低空通信重新招标', '本次为第二轮，最高限价99999万元。',
                    轮次='2', 金额='99999')
        rows = self.scan([('STOP', '终止'), ('NEW', '重招')])
        old = next(r for r in rows if r['轮次'] == '1')
        new = next(r for r in rows if r['轮次'] == '2')
        self.assertEqual(old['优先级'], '关闭')
        self.assertFalse(new['预算有据'])
        self.assertNotEqual(new['优先级'], 'P0')
