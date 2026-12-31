"""Independent read-only accounting on disposable, synthetic journal copies."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_automation import batch as b


class EfficiencyTest(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder=Path(directory.name)/'synthetic'
        self.x,self.y=b._efficiency_demo(self.folder)

    def refresh(self,data,record=None):
        scope=b.read(self.folder/'plan.json')
        (self.folder/'results.json').write_text(json.dumps(data),encoding='utf-8')
        b.next_batch(self.folder,scope,data,b.audit(scope,data,self.folder),record)
        return b._efficiency_snapshot(self.folder)

    def test_replay(self):
        self.assertIsNone(b._efficiency_diff(None,self.x)['新增证据数'])
        delta=b._efficiency_diff(self.x,self.y)
        self.assertEqual([delta[k] for k in ('新增尝试数','新增重复检索次数','已闭合数','有效推进组数','新增证据数')],[2,1,1,1,1])
        self.assertEqual(b._efficiency_diff(self.y,self.y)['有效推进组数'],0)
        advice=b._efficiency_advice(self.y)
        self.assertEqual(advice['建议顺序'],['检索日志:S0003','检索日志:S0002'])
        self.assertFalse(advice['允许跳过'])
        for raw in ('https://','V1.txt','虚构尝试',str(self.folder)):
            self.assertNotIn(raw,json.dumps([self.y,delta,advice],ensure_ascii=False))

    def test_unchanged_bytes_reuse(self):
        with patch.object(b,'file_facts',side_effect=AssertionError('rehashed evidence')),patch.object(b,'audit',side_effect=AssertionError('extra audit')):
            trusted=b._efficiency_snapshot(self.folder,trusted=True)
        self.assertEqual(trusted['项目'],self.y['项目'])
        self.assertEqual(b._efficiency_diff(trusted,self.y)['新增证据数'],0)

    def test_rollback_tampering_or_cross_scope(self):
        for bad in (dict(self.y,证据数=99),b._efficiency_snapshot(self.folder,'浙江省/绍兴市'),self.x):
            with self.assertRaises(ValueError):
                b._efficiency_diff(self.y,bad)
        (self.folder/'V1.txt').write_text('changed',encoding='utf-8')
        with self.assertRaises(ValueError):b._efficiency_snapshot(self.folder)

    def test_dropped_row_and_reopen(self):
        data=b.read(self.folder/'results.json')
        data['附件'][0]['状态']='待核'
        reopened=self.refresh(data)
        self.assertEqual(b._efficiency_diff(self.y,reopened)['重开数'],1)
        data['附件']=[]
        missing=self.refresh(data)
        diff=b._efficiency_diff(reopened,missing)
        self.assertEqual(diff['未见数'],1)
        self.assertEqual(diff['已闭合数'],0)

    def test_corrected_attempt_does_not_skip_recheck(self):
        data=b.read(self.folder/'results.json')
        attempts=b.read(self.folder/'尝试.json')
        visits=attempts['记录']
        visits[0].update(结果='受阻',方法='浏览器')
        visits[1].update(结果='受阻',证据='new.txt',网址='https://example.org/two')
        b.write(self.folder/'held.json',attempts)
        held=self.refresh(data,'held.json')
        self.assertEqual(held['受限待核数'],1)
        self.assertEqual(b._efficiency_diff(self.y,held)['已闭合数'],0)
        self.assertNotIn('检索日志:S0002',b._efficiency_advice(held)['建议顺序'])
        b.write(self.folder/'retry.json',dict(attempts,记录=[dict(visits[0],结果='进展',原因='页面已恢复')]))
        retry=self.refresh(data,'retry.json')
        self.assertIn('检索日志:S0002',b._efficiency_advice(retry)['建议顺序'])
        self.assertEqual(b._efficiency_diff(held,retry)['有效推进组数'],0)

    def test_request_exactness(self):
        r=dict(编号='检索日志:S0001',方法='站内',网址='https://example.org/p?q=x',实际检索词='低空',
               子任务号='D0',起始='2025-01-01',截止='2026-01-01',页码=1,请求指纹='b'*64,要求复查=False,上次受阻=False)
        req=[r,r,dict(r,子任务号='D1'),dict(r,页码=2),dict(r,要求复查=True),dict(r,上次受阻=True),
             dict(r,请求指纹='a'*64),dict(r,编号='检索日志:S0002'),dict(r,请求指纹=''),dict(r,备注='test')]
        result=b._efficiency_requests(req)
        self.assertEqual(result['可共用请求数'],1)
        self.assertEqual(result['请求建议'][1]['可共用首项'],1)
        self.assertFalse(result['允许跳过'])

    def test_one_page_can_prove_multiple_objects(self):
        data=b.read(self.folder/'results.json')
        v=data['文件版本'][0]
        data['附件'][0].update(路径=v['原件路径'],摘要值=v['摘要值'])
        shared=self.refresh(data)
        self.assertEqual(shared['证据数'],1)
        diff=b._efficiency_diff(self.x,shared)
        self.assertEqual(diff['已闭合数'],1)
        self.assertEqual(diff['新增证据数'],0)

    def test_changed_queue_rejected(self):
        p=self.folder/'续查'/'待办队列.json'
        q=b.read(p)
        q['可执行'][0]['尝试次数']+=1
        p.write_text(json.dumps(q),encoding='utf-8')
        for trust in (True,False):
            with self.assertRaises(ValueError):b._efficiency_snapshot(self.folder,trusted=trust)

    def test_opaque_id_is_stable(self):
        original='文件版本:名字和手机12345678901'
        masked=b._efficiency_name(original)
        self.assertNotIn('12345678901',masked)
        self.assertEqual(masked,b._efficiency_name(masked))
