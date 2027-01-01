"""Synthetic single-source procurement records. No network, personal data or actual project."""
import json
import unittest

from test_automation import batch as b


class TrackingTest(unittest.TestCase):
    def setUp(self):
        self.rows={k:dict(b._notice_parse(k,v),url=self.url(k[1:])) for k,v in b._notice_samples().items()}
        self.first=b._tracking_plan(list(self.rows.values()))

    @staticmethod
    def url(n):
        return 'https://example.org/notice/detail.html?id='+str(n)

    def next(self,old=None,omit=(),**changes):
        rows=[v for k,v in {**self.rows,**changes}.items() if k not in omit]
        return b._tracking_plan(rows,self.first if old is None else old)

    def test_replay_and_stable_keys(self):
        self.assertEqual(b._tracking_selftest()['重放新增数'],0)
        self.assertEqual(self.first,b._tracking_plan(list(self.rows.values())[::-1]))
        self.assertEqual(self.first['本轮配对'],['Z1','Z4'])
        self.assertEqual(len(self.first['新建议']),3)
        self.assertEqual(self.first['复核建议'][0]['关联'],['Z3'])
        self.assertIsNone(self.first['历史关联'][2]['amount'])
        self.assertEqual(self.first['历史关联'][2]['rate'],'8%')
        again=self.next(json.loads(json.dumps(self.first)))
        self.assertFalse(again['新建议'] or again['允许自动派单'] or again['允许自动归档'])
        self.assertEqual(again,self.next(again))
        self.assertEqual(len(again['差异']['内容未变']),7)
        self.assertEqual(again['复核建议'],self.first['复核建议'])

    def test_change_held_then_restore(self):
        changed=dict(self.rows['Z2'],sha256='a'*64,amount=90000)
        new=self.next(Z2=changed)
        self.assertEqual(new['records']['Z2'],self.rows['Z2'])
        self.assertEqual(new['待核版本']['Z2'],changed)
        self.assertEqual(len(new['新建议']),1)
        self.assertEqual(new['本轮配对'],['Z4'])
        self.assertNotEqual(new['历史关联'][0]['status'],self.first['历史关联'][0]['status'])
        repeat=self.next(new,Z2=changed)
        self.assertFalse(repeat['新建议'])
        self.assertEqual(repeat['待核版本']['Z2'],changed)
        absent=self.next(repeat,omit=['Z2'])
        self.assertEqual(len(absent['差异']['变更待核']),1)
        self.assertEqual(absent['差异']['本轮未见'],['Z2'])
        self.assertEqual(len(absent['新建议']),1)
        back=self.next(absent)
        self.assertEqual(back['差异']['恢复原摘要'],['Z2'])
        self.assertEqual(back['差异']['重新见到'],['Z2'])
        self.assertEqual(back['本轮配对'],['Z1','Z4'])
        self.assertEqual(len(back['恢复建议']),1)
        self.assertFalse(back['待核版本'] or back['新建议'])
        self.assertEqual(self.first['差异']['变更待核'],[])

    def test_missing_is_not_deleted_or_completed(self):
        no_result=self.next(omit=['Z5'])
        self.assertEqual(len(no_result['records']),7)
        self.assertEqual(no_result['差异']['本轮未见'],['Z5'])
        self.assertEqual(no_result['本轮配对'],['Z1'])
        self.assertFalse(no_result['历史关联'][2]['本轮已配对'])
        self.assertFalse(self.next(no_result,omit=['Z5'])['新建议'])
        no_hits=b._tracking_plan([],self.first)
        self.assertEqual(len(no_hits['差异']['本轮未见']),7)
        self.assertFalse(no_hits['本轮配对'])
        self.assertFalse(self.next(no_hits)['新建议'])

    def test_aliases_and_ambiguity_are_not_new_matches(self):
        alias=dict(self.rows['Z2'],id='Z11',url=self.url(11))
        a=self.next(Z11=alias)
        self.assertEqual(a['差异']['同内容多地址待核'],[['Z11','Z2']])
        self.assertEqual(len(a['records']),7)
        self.assertEqual(a['别名']['Z11'],alias)
        self.assertEqual(a['本轮配对'],['Z4'])
        self.assertFalse(self.next(a,Z11=alias)['新建议'])
        held=self.next(a)
        self.assertNotIn('Z1',held['本轮配对'])
        prior=self.next(Z11=dict(alias,sha256='b'*64))
        self.assertEqual(prior['本轮配对'],['Z4'])
        self.assertEqual([v['动作'] for v in prior['复核建议'] if 'Z2' in v['关联']],['人工核对歧义'])
        self.assertFalse(self.next(prior, Z11=dict(alias,sha256='b'*64))['新建议'])

    def test_repointed_announcement_does_not_interfere_silently(self):
        x=self.next(Z2=dict(self.rows['Z5'],id='Z2',url=self.url(2)))
        self.assertEqual(x['差异']['同内容多地址待核'],[['Z2','Z5']])
        self.assertFalse(x['本轮配对'])
        changed=dict(self.rows['Z5'],id='Z2',url=self.url(2),sha256='c'*64)
        y=self.next(Z2=changed)
        self.assertFalse(y['本轮配对'])
        self.assertTrue(all(not p['本轮已配对'] for p in y['历史关联']))

    def test_orphan_transition(self):
        result=b._tracking_plan([self.rows['Z2']])
        self.assertEqual(result['复核建议'][0]['动作'],'查原公示')
        ok=b._tracking_plan([self.rows['Z1'],self.rows['Z2']],result)
        self.assertEqual(ok['本轮配对'],['Z1'])
        self.assertEqual(ok['复核建议'][0]['动作'],'后续跟踪，不计在投')

    def test_same_digest_changed_fields_and_broken_keys_rejected(self):
        for delta in [dict(url=self.url(42)),dict(url=self.url(1)),dict(amount=12345),
                      dict(url='https://example.org/n?secret=xxx'),dict(rate='5%'),
                      dict(contact='other'),dict(id='Z1')]:
            with self.subTest(delta=delta),self.assertRaises(ValueError):
                self.next(Z2=dict(self.rows['Z2'],**delta))
        with self.assertRaises(ValueError):
            self.next(Z12=dict(self.rows['Z2'],id='Z12',url=self.url(12),amount=12345))
        with self.assertRaises(ValueError):
            self.next(dict(self.first,复核建议=[]))
        with self.assertRaises(ValueError):
            self.next(dict(self.first,允许自动派单=True))

    def test_new_snapshot_does_not_share_mutable_state(self):
        second=self.next()
        second['records']['Z1']['budget']=1
        self.assertNotEqual(self.first['records']['Z1']['budget'],1)
        self.assertNotEqual(self.rows['Z1']['budget'],1)
        with self.assertRaises(ValueError):
            self.next(second)
