"""Offline display contract. No client, live procurement records or external dependencies."""
import base64
import copy
import hashlib
import json
import re
import unittest

import test_automation as auto


b = auto.batch


def unpack(html):
    return json.loads(re.search(r'<script id="report" type="application/json">(.*?)</script>', html, re.S)[1])


def fixture():
    return dict(底册年份=2026, 基准日='2026-12-31', 虚构示例=True,
                区域=[dict(代码='000000', 名称='国家', 上级='', 层级='国家级', 路径='国家'),
                    dict(代码='110000', 名称='北京市', 上级='000000', 层级='省级', 路径='北京市'),
                    dict(代码='110105', 名称='朝阳区', 上级='110000', 层级='县级', 路径='北京市/朝阳区'),
                    dict(代码='UNPLACED', 名称='待定位', 上级='000000', 层级='待定位', 路径='待定位')],
                商机=[dict(线索号='01', 项目键='G', 项目成立=True, 项目号='001', 项目名称='示例设备', 业务编号='01',
                         区划代码='110105', 区划路径='北京市/朝阳区', 优先级='P2', 阶段='预算',
                         已核=True, 金额元='0.00', 金额性质='预算', 领域=['运维'], 评级依据=['本件已核'],
                         评分=45, 评分明细={'推进阶段':15, '需求线索':20, '近期核验':10, '窗口紧迫':0},
                         检索词=['采购意向'], 建议渠道='示例渠道', 跟进日='2027-01-04', 下一步='回查',
                         证据=[dict(节点号='Z01', 来源批次='B0', 定位='第2页', 已核=True, 原文短摘='运维服务')]),
                    dict(线索号='02', 项目键='G', 项目成立=False, 区划代码='UNPLACED', 优先级='待核',
                         阶段='线索', 区划提示='核地点', 拦截原因=['未定位'], 评分=0)])


class DeskViewTest(unittest.TestCase):
    def test_identity_evidence_and_scope(self):
        data = fixture()
        untouched = copy.deepcopy(data)
        html = b._deskview_html(data)
        self.assertEqual(data, untouched)
        self.assertEqual(html, b._deskview_html(data))
        view = unpack(html)
        self.assertTrue(view['虚构示例'])
        self.assertEqual('110000', view['区域'][2]['上级'])
        self.assertEqual('000000', view['区域'][0]['代码'])
        first, second = view['商机']
        for key in ('项目键','项目成立','线索号','项目号','区划代码','业务编号','优先级','已核','评分','评分明细',
                    '评级依据','领域','金额元','建议渠道','检索词','跟进日','下一步'):
            self.assertEqual(first[key], data['商机'][0][key], key)
        self.assertEqual('运维服务', first['证据'][0]['原文短摘'])
        self.assertFalse(second['项目成立'])
        self.assertEqual('UNPLACED', second['区划代码'])
        self.assertEqual(['未定位'], second['拦截原因'])
        for text in ('虚构演练','仅本级','含下辖','有线索地区','去重项目','证据回溯','导出筛选 CSV'):
            self.assertIn(text, html)

    def test_payload_safety_and_minimum_projection(self):
        data = fixture()
        marker = '</script><img src=x onerror=alert(1)><!--&\u2028\u2029𠮷'
        data.update(凭证='secret_top')
        data['区域'][0].update(代码外='secret_area')
        first, second = data['商机']
        first.update(项目名称=marker, 本地路径='secret_path', 评分=True, 已核='true',
                     评分明细={'secret_hidden':7}, 领域=['运维', {'notes':'secret_nested'}])
        first['证据'][0].update(原文短摘=marker, 链接='https://example.invalid/p?token=secret_query#more',
                             复核人='secret_name', 待核='secret_unknown')
        second['证据'] = [dict(链接='javascript:secret_action'), dict(链接='https://secret_user@example.invalid/p')]
        page = b._deskview_html(data)
        for text in ('<img','secret_','innerHTML','javascript:','unsafe-inline'):
            self.assertNotIn(text, page)
        self.assertEqual(2, page.count('</script>'))
        one, two = unpack(page)['商机']
        self.assertEqual(marker, one['项目名称'])
        self.assertFalse(one['已核'])
        self.assertNotIn('评分', one)
        self.assertEqual(marker, one['证据'][0]['原文短摘'])
        self.assertEqual('example.invalid/p', one['证据'][0]['链接'])
        self.assertFalse(any(node['链接'] for node in two['证据']))

    def test_hash_bound_resources_and_empty_report(self):
        for page in (b._deskview_html({}), b._deskview_html(fixture())):
            self.assertIn("default-src 'none'", page)
            self.assertNotRegex(page, r'(?i)\b(?:src|href|onload|onclick)\s*=')
            for tag in ('script','style'):
                code = re.search(f'<{tag}>(.*?)</{tag}>', page, re.S)[1]
                digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
                self.assertIn(f"{tag}-src 'sha256-{digest}'", page)
        self.assertEqual([], unpack(b._deskview_html({}))['商机'])
        self.assertIn('虚构演练', b._deskview_html({}))
        self.assertNotIn('虚构演练', b._deskview_html({'虚构示例': False}))
