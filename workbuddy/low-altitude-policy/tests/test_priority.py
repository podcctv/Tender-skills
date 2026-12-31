"""Presales prioritization from synthetic trace rows only."""
import copy
from datetime import date, timedelta
import unittest

from test_automation import batch as b


class CapabilityTests(unittest.TestCase):
    def test_presales_signals(self):
        fields = dict(原文短摘='低空机巢、统一调度、５Ｇ－Ａ、飞行服务、AI识别、巡检、维保、存量接入、起降场')
        hits = b._priority_matches(fields)
        self.assertEqual(set(hits), {'机巢', '政务调度', '通信感知', '飞行服务', 'AI识别',
                                    '巡检服务', '运维', '异构接入', '起降设施'})
        self.assertEqual(hits['通信感知'], ('原文短摘', '5G-A'))

    def test_exclusions_and_near_matches(self):
        for text in ('无人机房驻场运维', 'AI识别和交通统一调度', '铁路调度中心通感融合', '低空5G-AI、11.4GHz',
                     '低空不含机巢、统一调度及AI识别', '无人机巡检另行采购', '低空服务，运维除外',
                     '非本次采购范围的机巢', '不涉及低空，电梯维保', '低空本轮不采购机巢'):
            with self.subTest(text=text):
                self.assertFalse(b._priority_matches(dict(原文短摘=text)))

    def test_exclusion_supersedes_title(self):
        fields = dict(标题='无人机机巢及AI识别项目', 原文短摘='本次不含机巢及AI识别，仅采购巡检服务')
        self.assertEqual(set(b._priority_matches(fields)), {'巡检服务'})
        self.assertFalse(b._priority_matches(dict(标题='低空巡检应用', 原文短摘='本次不涉及低空')))
        self.assertFalse(b._priority_matches(dict(标题='低空应用', 原文短摘='非低空运维服务')))


class PriorityTests(unittest.TestCase):
    day = date(2030, 5, 1)

    def rate(self, stage='招标', **fields):
        row = dict(阶段=stage, 状态={'招标': '招标窗口待核', '意向': '意向跟踪',
                                    '结果': '结果已公告', '合同': '合同跟踪'}.get(stage, ''),
                   项目名称='虚构无人机巡检服务', 采购人='演示局', 实施地区='浙江省/绍兴市', 年度='2030',
                   标包='包一', 轮次='1', 业务编号='DEMO-1', 原文短摘='采购机巢和无人机巡检服务',
                   采购方式='公开招标', 动作='原始', 日期='2030-03-01', 核验日='2030-04-29',
                   截止日='2030-05-06' if stage == '招标' else '', 政策有据=True, 预算有据=True,
                   已核=True, 问题=[], 金额待核=False, 虚构示例=True)
        row.update(fields)
        original = copy.deepcopy(row)
        result = b._priority_rate(row, self.day)
        self.assertEqual(row, original)
        self.assertEqual(result['评分'], sum(result['评分明细'].values()))
        self.assertTrue(0 <= result['评分'] <= 100)
        self.assertTrue(result['评级依据'] and result['下一步'])
        if result['优先级'] not in ('P0', 'P1', 'P2'):
            self.assertFalse(result['评分明细'])
        if result['优先级'] == '待核':
            self.assertTrue(result['拦截原因'])
        if result['跟进日']:
            self.assertGreaterEqual(date.fromisoformat(result['跟进日']), self.day)
        return result

    def test_windows_and_age(self):
        for days, age, expected in ((1, 1, 'P0'), (14, 7, 'P0'), (15, 7, 'P1'), (1, 8, 'P1')):
            with self.subTest(days=days, age=age):
                due = (self.day + timedelta(days=days)).isoformat()
                verified = (self.day - timedelta(days=age)).isoformat()
                result = self.rate(截止日=due, 核验日=verified)
                self.assertEqual(result['优先级'], expected)
                self.assertLess(result['跟进日'], due)
        urgent = self.rate()
        self.assertEqual((urgent['评分'], urgent['跟进日']), (100, '2030-05-01'))
        self.assertIn('资格', urgent['下一步'])
        self.assertIn('供电', urgent['下一步'])

    def test_stage_gates_and_history(self):
        for stage, expected in [('线索', '观察'), ('政策', '观察'), ('计划', '观察'), ('资金', 'P2'),
                                ('预算', 'P2'), ('意向', 'P1'), ('结果', '存量'), ('合同', '存量')]:
            with self.subTest(stage=stage):
                self.assertEqual(self.rate(stage, 供应商='演示中标人')['优先级'], expected)
        self.assertEqual(self.rate('结果')['优先级'], '待核')
        self.assertEqual(self.rate(截止日='2030-04-20', 状态='结果待查')['优先级'], '关闭')
        for stop in ('废标', '流标', '撤销', '终止'):
            self.assertEqual(self.rate(动作=stop, 状态='已'+stop, 截止日='')['优先级'], '关闭')

    def test_no_money_boost_or_keyword_only(self):
        a = self.rate(金额元='1.00')
        bignum = self.rate(金额元='1000000000000.00', 信号原文='机巢、巡检、巡检、巡检')
        self.assertEqual(a['评分'], bignum['评分'])
        self.assertEqual(self.rate(预算有据=False, 金额元='9999999999.00')['优先级'], 'P1')
        self.assertEqual(self.rate(项目名称='低空经济会议', 原文短摘='会展宣传海报')['优先级'], '观察')
        self.assertEqual(self.rate(项目名称='弱电巡检', 原文短摘='通信机房空调运维')['优先级'], '观察')

    def test_conflicts_never_score(self):
        for fields in (dict(动作='暂停'), dict(动作='撤销'), dict(状态='已废标'),
                       dict(动作='更正', 问题=['未核前件']), dict(问题=['依据冲突']), dict(已核='true'),
                       dict(截止日='2030-05-01', 状态='截止时刻待核'), dict(截止日='2030-05-01'),
                       dict(截止日='2030-04-30'), dict(截止日=''), dict(截止日='2030-02-29'),
                       dict(采购方式='单一来源'), dict(状态='采购渠道待核'), dict(采购人='待核'),
                       dict(标题='低空巡检废标公告'), dict(轮次='0'), dict(标包='项目整体'),
                       dict(日期=''), dict(核验日='2030-05-02'), dict(核验日='2030-01-01'),
                       dict(金额待核=True), dict(穿透状态='上游待补，金额待核')):
            with self.subTest(fields=fields):
                self.assertEqual(self.rate(**fields)['优先级'], '待核')
