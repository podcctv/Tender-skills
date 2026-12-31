"""Offline presentation tests for independently scoped evidence snapshots."""
import base64
import copy
import hashlib
import json
import re
import unittest

import test_automation as auto


b = auto.batch


def unpack(page):
    body = re.search(r'<script id="report" type="application/json">(.*?)</script>', page, re.S)
    return json.loads(body[1])


def fixture():
    return {
        '虚构示例': True, '基准日': '2030-05-01',
        '项目': [dict(项目号='0001', 项目名称='示例平台', 采购人='示例甲', 节点号=['P','A'], 已核节点号=['P']),
               dict(项目号='0001', 项目名称='示例平台', 采购人='示例乙', 节点号=['P','B'], 已核节点号=['P','B'])],
        '节点': [dict(节点号='P', 类型='政策', 已核=True, 标题='示例文件'),
               dict(节点号='A', 类型='预算', 已核=False, 问题=['等待原件'], 金额=0, 单位='元'),
               dict(节点号='B', 类型='结果', 已核=True, 金额='1.10', 单位='万元', 供应商='示例丙')],
        '关联': [dict(关联号='L1', 上游='P', 下游='A', 已核=False, 问题=['待核']),
               dict(关联号='L2', 上游='P', 下游='B', 已核=True, 定位='示例页')],
        '缺口': [dict(缺口号='G01', 对象='L1', 问题='待核', 下一步='补查')],
        '金额': dict(汇总=[dict(节点号='B', 金额元='11000.00', 状态='已核')],
                   明细=[dict(节点号='A', 处理='不计')], 提示=[dict(节点号='A|B', 说明='分开核对')]),
        '标包': [dict(节点号='B', 状态='待核', 下一步='补查', 标包='01', 轮次='02', 复核原因='待补')]
    }


class FlowViewer(unittest.TestCase):
    def test_same_project_id_distinct_owners_and_link_holds(self):
        report = fixture()
        old = copy.deepcopy(report)
        page = b._flowview_html(report)
        self.assertEqual(report, old)
        self.assertEqual(page, b._flowview_html(report))
        data = unpack(page)
        self.assertEqual(report['项目'], data['项目'])
        self.assertEqual(report['关联'], data['关联'])
        self.assertEqual(report['缺口'], data['缺口'])
        self.assertEqual(report['金额']['提示'], data['提示'])
        self.assertEqual('11000.00', data['汇总'][0]['金额元'])
        self.assertEqual('0', data['节点'][1]['金额'])
        self.assertEqual('1.10', data['节点'][2]['金额'])
        self.assertEqual(report['标包'], data['标包'])
        for text in ('虚构演练', '证据关联', '资金核对', '采购跟踪', '待补证据', '原文短摘'):
            self.assertIn(text, page)

    def test_script_breakout_and_front_end_data_minimization(self):
        raw = '</script><img src=x onerror=alert(1)><!-- & 𠮷\u2028'
        data = fixture()
        data['本地文件'] = 'secret_global'
        data['节点'][0].update(原文短摘=raw, 本机路径='secret_local', 链接='https://sample.invalid/p?token=secret_query#more')
        data['节点'][1].update(链接='javascript:secret_js', 已核='true')
        data['节点'][2].update(链接='https://secret_user@sample.invalid/abc')
        data['项目'][1].update(项目名称=raw, 自定义={'secret_custom': 1})
        data['关联'][0]['问题'] = [raw, {'secret_nested': 1}]
        page = b._flowview_html(data)
        self.assertNotIn('secret_', page)
        self.assertNotIn('<img', page)
        self.assertNotIn('innerHTML', page)
        self.assertNotIn('javascript:', page)
        self.assertEqual(2, page.count('</script>'))
        out = unpack(page)
        self.assertEqual(raw, out['节点'][0]['原文短摘'])
        self.assertEqual([raw], out['关联'][0]['问题'])
        self.assertEqual('sample.invalid/p', out['节点'][0]['链接'])
        self.assertFalse(out['节点'][1]['已核'])
        self.assertFalse(out['节点'][1]['链接'])
        self.assertFalse(out['节点'][2]['链接'])

    def test_offline_policy_hashes_and_empty_report(self):
        for page in (b._flowview_html({}), b._flowview_html(fixture())):
            self.assertIn("default-src 'none'", page)
            self.assertNotIn('unsafe-inline', page)
            self.assertNotRegex(page, r'(?i)\b(?:src|href|onload|onclick)\s*=')
            for tag in ('script', 'style'):
                code = re.search(f'<{tag}>(.*?)</{tag}>', page, re.S)[1]
                digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
                self.assertIn(f"{tag}-src 'sha256-{digest}'", page)
        self.assertEqual([], unpack(b._flowview_html({}))['项目'])
        self.assertIn('虚构演练', b._flowview_html({}))
        self.assertNotIn('虚构演练', b._flowview_html({'虚构示例': False}))
