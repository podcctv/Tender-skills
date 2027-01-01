"""Trace selected historical bytes without attributing how they were stored."""
import unittest
import test_attemptvault as fixtures


class AttemptTrace(unittest.TestCase):
    def setUp(self):
        v=self.v=fixtures.AttemptVault()
        self.addCleanup(v.doCleanups)
        v.setUp()

    def test_real_copy_and_preview_have_different_replay_counts(self):
        v=self.v
        one=v.visit(b'old',1)
        two=v.visit(b'new',2)
        three=v.visit(b'new',3)
        v.prior()
        alt=v.home/'old.html'
        alt.write_bytes(b'old')
        opts=['--preview','--trace',one['记录号'],'--trace',two['记录号']]
        before=v.cli(*opts,'--candidate',alt)
        self.assertEqual((before['已可回放数'],before['已保全数'],before['可新增件数'],before['缺口数']),(2,0,2,0))
        self.assertEqual(before['当前不可回放数'],1)
        self.assertFalse(before['逐条复核'][0]['可回放'])
        self.assertFalse(v.vault.exists())
        added=v.cli('--candidate',alt)
        self.assertEqual((added['已可回放数'],added['已保全数'],added['新增保全数']),(3,3,2))
        after=v.cli(*opts)
        self.assertEqual((after['当前不可回放数'],after['已保全数'],after['新增保全数']),(0,3,0))
        seen=after['逐条复核']
        self.assertEqual(len(seen),2)
        self.assertEqual(seen[0]['原路径摘要'],three['摘要值'])
        self.assertTrue(seen[0]['留存相符'] and not seen[0]['原路径相符'])
        self.assertEqual(seen[0]['留存摘要'],one['摘要值'])
        self.assertEqual(seen[1]['留存字节数'],3)
        self.assertNotIn(str(v.home),str(after))

    def test_preexisting_copy_does_not_prove_creation_and_corruption_is_not_hidden(self):
        v=self.v
        item=v.visit(b'plain')
        v.prior()
        slot=fixtures.b._evidencecare_slot(v.folder,v.plan['范围号'],item['摘要值'])
        slot.parent.mkdir(parents=True)
        slot.write_bytes(v.source.read_bytes())
        args=['--preview','--trace',item['记录号']]
        ok=v.cli(*args)
        self.assertEqual(ok['新增保全数'],0)
        detail,=ok['逐条复核']
        self.assertEqual(detail['写入来源'],'不凭现有字节推断')
        self.assertEqual(detail['原路径摘要'],detail['留存摘要'])
        self.assertTrue(detail['可回放'])
        slot.write_bytes(b'wrong')
        failed=v.cli(*args)
        self.assertFalse(failed['逐条复核'][0]['可回放'])
        self.assertEqual(failed['当前不可回放数'],1)
        self.assertEqual(failed['缺口'][0]['代码'],'EVIDENCE_VAULT_CONFLICT')
        self.assertEqual(slot.read_bytes(),b'wrong')

    def test_bad_trace_never_starts_writing(self):
        v=self.v
        rid=v.visit(b'bytes')['记录号']
        v.prior()
        for args in [('--trace',rid),('--preview','--trace',rid[:8]),
                     ('--preview','--trace',rid,'--trace',rid)]:
            with self.assertRaises(ValueError):
                v.cli(*args)
        self.assertFalse(v.vault.exists())
