"""Simulate lost upload responses using isolated, offline collaboration fixtures."""
import unittest
from datetime import timedelta
import test_collab as fixtures


class UploadResume(unittest.TestCase):
    def setUp(self):
        self.c=c=fixtures.Collaboration()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.run_id=c.call()['运行号']
        self.args=['--run',self.run_id,'--key',c.key]
        self.assertTrue(c.call('upload',*self.args)['允许上传'])
        self.note=c.folder/'续查'/('上传断点-'+c.key+'.json')

    def test_new_plan_and_late_receipt(self):
        c=self.c
        first=c.call()
        item=first['上传恢复'][0]
        self.assertEqual(item['原运行号'],self.run_id)
        self.assertNotEqual(first['运行号'],self.run_id)
        self.assertEqual(item['状态'],'传输结果待核')
        self.assertFalse(item['允许上传'])
        self.assertEqual(first['判断'][0]['处置'],'本机已取待归档')
        self.assertFalse(c.call('upload','--run',first['运行号'],'--key',c.key)['允许上传'])
        c.data.update(远端文件=[c.file])
        ready=c.call()['上传恢复'][0]
        self.assertEqual(ready['状态'],'可核销')
        self.assertFalse(ready['已入索引'])
        result=c.call('settle','--run',ready['原运行号'],'--key',ready['摘要值'])
        self.assertEqual(result['回执'],c.file)
        self.assertEqual(result['索引草稿']['摘要值'],c.key)
        self.assertEqual(c.call()['上传恢复'][0]['状态'],'已核待登记')
        c.data.update(索引=[c.record])
        self.assertEqual(c.call()['上传恢复'],[])
        self.assertFalse(c.call('upload',*self.args)['允许上传'])

    def test_new_claim_head_is_required_for_old_ticket(self):
        c=self.c
        old=c.events[-1]
        when=c.now+timedelta(seconds=1)
        c.events.append(fixtures.b._board_event(**{**old,'动作':'续期','上一记录':old['记录号'],'记录号':'',
                        '时间':when.isoformat(),'期限':(when+timedelta(hours=2)).isoformat()}))
        c.data.update(远端文件=[c.file])
        c.call('settle',*self.args,error=True)  # stale head
        ready=c.call(home=c.home)['上传恢复'][0]
        self.assertEqual(ready['原运行号'],self.run_id)
        self.assertEqual(c.call('settle',*self.args,home=c.home)['状态'],'已核')

    def test_legacy_ticket_migrates_before_plan_replacement(self):
        c=self.c
        self.note.unlink()  # No locator in 1.4.1.
        for _ in range(2):
            self.assertEqual(c.call()['上传恢复'][0]['原运行号'],self.run_id)
        self.assertNotIn('凭证',self.note.read_text(encoding='utf-8'))
        self.note.unlink()  # Legacy plan has already lost its original run.
        missing=c.call()['上传恢复'][0]
        self.assertEqual(missing['状态'],'凭证待核')
        self.assertIsNone(missing['原运行号'])
        self.assertFalse(c.call('upload',*self.args)['允许上传'])

    def test_ambiguous_listing_never_reopens(self):
        c=self.c
        for change in ({'大小':1},{'摘要值':'a'*64},{'远端路径':c.file['远端路径']+'.copy'}):
            c.data.update(远端文件=[{**c.file,**change}])
            self.assertEqual(c.call()['上传恢复'][0]['状态'],'路径或内容冲突')
            c.call('settle',*self.args,error=True)
        c.data.update(远端文件=[],目录完整=False)
        c.call(error=True)
        c.data.update(目录完整=True)
        self.assertFalse(c.call('upload',*self.args)['允许上传'])
        self.assertEqual(c.call('reopen',*self.args,'--no-inflight')['状态'],'已释放')
        self.assertEqual(c.call()['上传恢复'],[])
