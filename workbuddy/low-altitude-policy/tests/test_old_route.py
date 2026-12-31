"""Upgrade tests for pre-layout-change tickets. Synthetic profiles and snapshots only."""
import hashlib
import unittest

import test_collab as fixtures
import test_team_cli as cli


def sha(data):
    return hashlib.sha256(data).hexdigest()


class OldRoute(unittest.TestCase):
    def setUp(self):
        c=self.c=fixtures.Collaboration()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.logs=c.folder/'logs'
        self.logs.mkdir()

    def old_path(self,obj):
        return '/'.join([self.c.data['目标'],obj['旧相对目录'],obj['文件名']])

    def send(self,item,legacy=True):
        c=self.c
        args=['--run',c.call()['运行号'],'--key',item['上传键']]
        grant=c.call('upload',*args)
        self.assertEqual(grant['远端路径'],item['远端路径'])
        self.assertNotEqual(grant['远端路径'],self.old_path(item))
        ticket=next(c.home.rglob('ticket-*.json'))
        private=cli.load(ticket)
        self.assertEqual(private['上传原路径'],item['远端路径'])
        if legacy:  # Recreate the original ticket schema; leave the underlying lease untouched.
            private.pop('上传原路径')
            cli.save(ticket,private)
        return args,ticket

    def packed(self):
        self.c.fixture.team('--html-zip')
        return cli.load(self.c.fixture.manifest)['待核上传'][0]

    def remote_zip(self,obj,path):
        raw=(self.c.folder/obj['暂存路径']).read_bytes()
        (self.logs/'download.zip').write_bytes(raw)
        return dict(文件标识='test-zip',远端路径=path,摘要值=sha(raw),大小=len(raw),已核=True,回读路径='logs/download.zip')

    def test_raw_pending_then_settled_before_index_uses_old_route(self):
        c=self.c
        args,ticket=self.send(c.obj)
        before=ticket.read_bytes()
        path=self.old_path(c.obj)
        self.assertEqual(c.call()['上传恢复'][0]['远端路径'],path)
        self.assertFalse(c.call('upload',*args)['允许上传'])
        c.data.update(远端文件=[{**c.file,'远端路径':path}])
        self.assertEqual(c.call()['上传恢复'][0]['状态'],'可核销')
        result=c.call('settle',*args)
        self.assertEqual(result['回执']['远端路径'],path)
        self.assertEqual(c.call()['上传恢复'][0]['状态'],'已核待登记')
        c.data.update(索引=[{**result['索引草稿'],**result['回执']}])
        self.assertEqual(c.call()['上传恢复'],[])
        self.assertEqual(ticket.read_bytes(),before)

    def test_matching_digest_at_other_route_cannot_take_over_old_or_new_ticket(self):
        c=self.c
        args,ticket=self.send(c.obj)
        before=ticket.read_bytes()
        old={**c.file,'远端路径':self.old_path(c.obj),'文件标识':'old-doc'}
        for files in ([c.file],[c.file,old],[{**c.file,'摘要值':'a'*64},old]):
            c.data.update(远端文件=files)
            self.assertEqual(c.call()['上传恢复'][0]['状态'],'路径或内容冲突')
            c.call('settle',*args,error=True)
            c.call('reopen',*args,'--no-inflight',error=True)
        self.assertEqual(ticket.read_bytes(),before)
        c.data.update(远端文件=[])
        self.assertEqual(c.call('reopen',*args,'--no-inflight')['状态'],'已释放')
        # A subsequent, explicitly initiated transfer pins the new location.
        new=['--run',c.call()['运行号'],'--key',c.key]
        self.assertTrue(c.call('upload',*new)['允许上传'])
        c.data.update(远端文件=[old])
        self.assertEqual(c.call()['上传恢复'][0]['状态'],'路径或内容冲突')
        c.call('settle',*new,error=True)

    def test_old_zip_requires_same_verified_archive_and_receipt(self):
        c=self.c
        packed=self.packed()
        args,ticket=self.send(packed)
        before=ticket.read_bytes()
        old=self.old_path(packed)
        remote=self.remote_zip(packed,old)
        c.data.update(远端文件=[remote])
        self.assertEqual(c.call()['上传恢复'][0]['远端路径'],old)
        reply=c.call('settle',*args)
        self.assertEqual(reply['回执']['封装摘要'],packed['上传键'])
        self.assertEqual(reply['回执']['远端路径'],old)
        manifest=cli.load(c.fixture.manifest)
        report=c.fixture.mock_readback(manifest)
        report['回执'][0].update(摘要值=c.key,远端路径=old,回读路径=remote['回读路径'])
        self.assertEqual(c.fixture.reconcile(report)['已核回执数'],2)
        report['回执'][0]['远端路径']=old.replace('示例市','其他市')
        c.fixture.reconcile(report,error=True)
        self.assertEqual(ticket.read_bytes(),before)

    def test_legacy_raw_and_attachment_receipts_are_reusable_in_zip_mode(self):
        c=self.c
        report=c.fixture.mock_readback(c.doc)
        for receipt,item in zip(report['回执'],c.doc['待核上传']):
            receipt['远端路径']=self.old_path(item)
        self.packed()
        self.assertEqual(c.fixture.reconcile(report)['待核上传数'],0)
        report['回执'].append({**report['回执'][0],'文件标识':'other','远端路径':c.obj['远端路径']})
        c.fixture.reconcile(report,error=True)

    def test_legacy_web_isolated_then_new_zip_indexed_without_moving_web(self):
        c=self.c
        args,ticket=self.send(c.obj)
        before=ticket.read_bytes()
        path=self.old_path(c.obj)
        converted=b'web export'
        transfer=b'{"id":"converted-web"}'
        (self.logs/'receipt.json').write_bytes(transfer)
        (self.logs/'export.txt').write_bytes(converted)
        web=dict(文件标识='converted-web',远端路径=path.rsplit('.',1)[0],节点类型='网页',
                 已核=True,大小=len(converted),摘要值=sha(converted),回读路径='logs/export.txt')
        proof=dict(**web,表标识='T-1',任务号='one',原路径=path,原摘要=c.key,原大小=c.obj['大小'],
                   原运行号=args[1],读取时间=c.now.isoformat(),原上传回执='logs/receipt.json',
                   原上传回执摘要=sha(transfer),上传者已核=True,原传输已结束=True,自动转换已核=True)
        cli.save(self.logs/'proof.json',proof)
        isolate=[*args,'--conversion','logs/proof.json','--no-inflight']
        c.data.update(远端文件=[web,{**c.file,'摘要值':'e'*64}])
        c.call('isolate',*isolate,error=True)
        c.data.update(远端文件=[web])
        self.assertFalse(c.call('isolate',*isolate)['允许上传'])
        packed=self.packed()
        view=c.call()
        self.assertEqual(view['未入索引'],[])
        zipargs=['--run',view['运行号'],'--key',packed['上传键']]
        grant=c.call('upload',*zipargs)
        self.assertEqual(grant['远端路径'],packed['远端路径'])
        c.data.update(远端文件=[web,self.remote_zip(packed,packed['远端路径'])])
        reply=c.call('settle',*zipargs)
        doc={**reply['回执'],**reply['索引草稿']}
        self.assertEqual(doc['网页派生']['远端路径'],web['远端路径'])
        c.data.update(索引=[doc])
        next(c.home.rglob('web-*.json')).unlink()
        after=c.call()
        self.assertEqual((after['未入索引'],after['上传恢复']),([],[]))
        self.assertEqual(ticket.read_bytes(),before)
        for other in ('其他市','其他市/示例市','../示例市'):
            changed={**doc['网页派生'],'远端路径':web['远端路径'].replace('示例市',other)}
            with self.assertRaises(ValueError):
                fixtures.b._check_archive_doc({**doc,'网页派生':changed})
