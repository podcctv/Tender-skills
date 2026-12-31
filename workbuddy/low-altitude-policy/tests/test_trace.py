"""Run against local byte fixtures only. No real jurisdiction or project evidence."""
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import json
import test_automation as auto

b=auto.batch


class Trace(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'sources'
        self.base,self.ctx,self.idx=b._trace_demo(self.src)
        self.dirs=sorted(self.src.iterdir())
        self.events=next(p for p in self.dirs if p.name=='采购公告')

    def scan(self,dt='2030-05-01'):
        return b._trace_scan(self.base,self.ctx,self.idx,date.fromisoformat(dt))

    def pick(self,typ,lot=None):
        return next(n for n in self.idx['节点'] if n['类型']==typ and (not lot or n['标包']==lot))

    def test_split_and_contract(self):
        report=self.scan()
        self.assertTrue(report['虚构示例'])
        self.assertEqual(len(report['项目']),2)
        self.assertEqual(len(report['关联']),11)
        self.assertEqual(len(report['缺口']),1)
        self.assertEqual({r['状态'] for r in report['标包']},{'合同跟踪','意向跟踪','招标窗口待核'})
        paths={r['标包']:r for r in report['穿透路径']}
        self.assertEqual(paths['包一']['政策层级'],['国家级','省级','市级','县级'])
        self.assertEqual(len(paths['包一']['节点路径']),11)
        self.assertEqual(paths['项目整体']['穿透状态'],'上游待补')
        money={r['金额性质']:r['金额元'] for r in report['金额']['汇总'] if r['采购人']=='虚构甲单位'}
        self.assertEqual(money,dict(资金下达='1200000.00',财政预算='1800000.00',意向金额='1800000.00',
                                    最高限价='1800000.00',成交金额='1050000.00',合同金额='1050000.00'))

    def test_replay(self):
        r=self.scan('2030-01-15')
        self.assertEqual(r['时间排除数'],7)
        self.assertEqual(r['标包'],[])
        self.assertNotIn('CG-01',json.dumps(r,ensure_ascii=False))
        self.assertEqual(next(a['金额元'] for a in r['金额']['汇总'] if a['阶段']=='预算'),'2000000.00')
        r=self.scan('2030-04-01')
        self.assertEqual({l['状态'] for l in r['标包']},{'截止时刻待核','招标窗口待核'})

    def test_scope(self):
        self.assertEqual(self.base,b._trace_prepare(self.dirs+self.dirs)[0])
        self.idx['源快照'].clear()
        with self.assertRaises(ValueError):self.scan()

    def test_tamper(self):
        (self.events/'evidence/V1.txt').write_text('changed')
        r=self.scan()
        self.assertFalse(any('政策经专项' in p['穿透状态'] for p in r['穿透路径']))
        self.assertIn('SHA-256',json.dumps(r['缺口'],ensure_ascii=False))

    def test_immutable(self):
        self.idx['节点'][0]['定位']='changed'
        with self.assertRaises(ValueError):self.scan()

    def test_cannot_hide_award_by_changing_date(self):
        self.pick('结果')['日期']='2031-01-01'
        with self.assertRaises(ValueError):self.scan()

    def test_bool_type(self):
        self.idx['节点'][0]['原文已核']=1
        with self.assertRaises(ValueError):self.scan()

    def test_changed_finance(self):
        self.pick('招标','包一')['金额性质']='采购预算'
        self.pick('招标','包二')['币种']='USD'
        r=self.scan()
        self.assertFalse(any(a['阶段']=='招标' for a in r['金额']['汇总']))

    def test_stale(self):
        next(e for e in self.idx['关联'] if e['关系']=='预算调整')['关联已核']=False
        r=self.scan()
        self.assertEqual(next(a['金额元'] for a in r['金额']['汇总'] if a['阶段']=='预算'),'')
        self.assertFalse(any('政策经专项' in p['穿透状态'] for p in r['穿透路径']))

    def test_review_date(self):
        self.pick('结果')['核验日']='2030-06-30'
        r=self.scan()
        self.assertFalse(any(p['状态']=='合同跟踪' for p in r['标包']))

    def test_wrong_supplier(self):
        self.pick('合同')['供应商']='another'
        r=self.scan()
        self.assertTrue(any(l['状态']=='待核' and l['标包']=='包一' for l in r['标包']))
        self.assertTrue(any(l['状态']=='招标窗口待核' and l['标包']=='包二' for l in r['标包']))

    def test_dangling(self):
        self.idx['关联'][0]['上游']='unknown'
        with self.assertRaises(ValueError):self.scan()

    def test_cannot_multiply(self):
        self.idx['关联'].append(dict(self.idx['关联'][0],关联号='M-1'))
        with self.assertRaises(ValueError):self.scan()

    def test_new_link(self):
        self.idx['关联'][0]['关联号']='M-1'
        self.assertEqual(sum(x['已核'] for x in self.scan()['关联']),11)

    def test_invented_proof(self):
        self.idx['关联'][0]['原文短摘']='DEMO-N 伪造摘录'
        r=self.scan()
        self.assertFalse(any(len(t['政策层级'])==4 for t in r['穿透路径']))

    def test_geography(self):
        a=dict(self.pick('政策'),发文地区='浙江省/杭州市',业务编号='DEMO-D')
        out=b._trace_edge(self.idx['关联'][3],dict(a,已核=True),dict(self.pick('资金'),已核=True),date(2030,5,1))
        self.assertIn('政策发文地不覆盖下游范围',out['问题'])

    def test_cycle(self):
        nodes={k:dict(类型='政策') for k in 'abc'}
        edges=[dict(上游=k,下游=v,关系='政策依据',已核=True,问题=[]) for k,v in ('ab','ba','bc')]
        self.assertEqual(len(b._trace_graph(nodes,edges)),3)
        self.assertFalse(any(e['已核'] for e in edges))

    def test_cannot_cross_round(self):
        a=next(n for n in self.idx['节点'] if n['业务编号']=='YS-02')
        x=next(n for n in self.idx['节点'] if n['业务编号']=='YX-01')
        e=next(e for e in self.idx['关联'] if e['关系']=='采购意向')
        self.assertFalse(b._trace_edge(e,dict(a,已核=True,轮次='2'),dict(x,已核=True),date(2030,5,1))['已核'])

    def test_candidates_only(self):
        report=b._trace_scan(self.base,self.ctx,self.base,date(2030,5,1))
        self.assertGreater(len(report['关联']),0)
        self.assertFalse(any(e['已核'] for e in report['关联']))

    def test_no_mixing(self):
        extra=self.root/'other';extra.mkdir()
        b.write(extra/'results.json',dict(文件版本=[]))
        with self.assertRaises(ValueError):b._trace_prepare(self.dirs+[extra])

    def test_no_output_in_batch(self):
        with self.assertRaises(ValueError):
            b._trace_run(SimpleNamespace(trace_cmd='prepare',batches=self.dirs,out=self.events/'copy'))

    def test_cli_roundtrip(self):
        out=self.root/'out'
        src={p:p.read_bytes() for p in self.src.rglob('*') if p.is_file()}
        ix=self.root/'idx.json'
        b.write(ix,self.idx)
        args=SimpleNamespace(trace_cmd='scan',batches=self.dirs,index=ix,as_of='2030-05-01',out=out)
        res=b._trace_run(args)
        self.assertEqual(res['已核关联'],11)
        self.assertEqual(len(list(out.glob('*.csv'))),9)
        self.assertEqual(b.read(out/'穿透报告.json'),self.scan())
        self.assertEqual(src,{p:p.read_bytes() for p in self.src.rglob('*') if p.is_file()})
        with self.assertRaises(ValueError):b._trace_run(args)
